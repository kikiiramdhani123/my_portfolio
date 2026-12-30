"""Satu run benchmark. Dipanggil sebagai subprocess oleh benchmark.run supaya tiap run mulai dari nol
(tanpa cache, JVM, atau memori sisa run sebelumnya). Baris terakhir stdout berisi hasil dalam JSON.

Mode:
  e2e      pipeline lengkap seperti main.py (CSV + API -> PostgreSQL)
  compute  extract CSV + transform + summary saja (tanpa database dan internet), untuk uji skala
"""

import argparse
import json
import logging
import threading
import time
from pathlib import Path

import pandas as pd
import psutil

from olist_pipeline.config import DATA_DIR, setup_logging

MB = 1024 * 1024


class ResourceSampler(threading.Thread):
    """Ambil sampel memori (RSS) dan waktu CPU proses ini plus proses JVM anaknya.

    Memori Spark kebanyakan ada di JVM, jadi kalau cuma mengukur Python, Spark kelihatan hemat padahal tidak.
    """

    def __init__(self, interval: float = 0.2):
        super().__init__(daemon=True)
        self.interval, self.process = interval, psutil.Process()
        self.peak_python = self.peak_jvm = self.peak_total = 0
        self.jvm_cpu = 0.0
        self._stop_event = threading.Event()

    def _jvm(self) -> list[psutil.Process]:
        try:
            return [c for c in self.process.children(recursive=True) if "java" in c.name().lower()]
        except psutil.Error:
            return []

    def sample(self) -> None:
        python = self.process.memory_info().rss
        jvm, cpu = 0, 0.0
        for child in self._jvm():
            try:
                jvm += child.memory_info().rss
                times = child.cpu_times()
                cpu += times.user + times.system
            except psutil.Error:
                pass
        self.peak_python = max(self.peak_python, python)
        self.peak_jvm = max(self.peak_jvm, jvm)
        self.peak_total = max(self.peak_total, python + jvm)
        self.jvm_cpu = max(self.jvm_cpu, cpu)

    def run(self) -> None:
        while not self._stop_event.is_set():
            self.sample()
            time.sleep(self.interval)

    def stop(self) -> dict[str, float]:
        self._stop_event.set()
        self.join()
        info = self.process.memory_info()
        exact_peak = getattr(info, "peak_wset", 0)   # Windows: puncak working set dari OS
        times = self.process.cpu_times()
        return {
            "peak_python_mb": round(max(self.peak_python, exact_peak) / MB),
            "peak_jvm_mb": round(self.peak_jvm / MB),
            "peak_total_mb": round(max(self.peak_total, exact_peak) / MB),
            "cpu_python_s": round(times.user + times.system, 1),
            "cpu_jvm_s": round(self.jvm_cpu, 1),
        }


def synthetic_rates() -> pd.DataFrame:
    """Kurs tetap untuk mode compute supaya tidak butuh internet."""
    days = pd.date_range("2016-08-26", "2018-10-17", freq="B").strftime("%Y-%m-%d")
    return pd.DataFrame({"rate_date": days, "base_currency": "BRL", "quote_currency": "USD", "rate": "0.3"},
                        dtype="str")


def run_compute(engine: str, data_dir: Path, timer) -> dict[str, int]:
    if engine == "pandas":
        from olist_pipeline.pandas_engine.extract import extract_csv_files
        from olist_pipeline.pandas_engine.summary import build_summaries
        from olist_pipeline.pandas_engine.transform import transform_all

        raw = timer.run("Extract CSV", extract_csv_files, data_dir) | {"exchange_rates": synthetic_rates()}
        clean = timer.run("Transform + quality check clean", transform_all, raw)
        mart = timer.run("Summary + rekonsiliasi mart", build_summaries, clean)
        return {"raw": sum(map(len, raw.values())), "clean": sum(map(len, clean.values())),
                "mart": sum(map(len, mart.values()))}

    from olist_pipeline.spark_engine import rows
    from olist_pipeline.spark_engine.extract import extract_csv_files, from_pandas
    from olist_pipeline.spark_engine.session import get_spark
    from olist_pipeline.spark_engine.summary import build_summaries
    from olist_pipeline.spark_engine.transform import transform_all

    spark = timer.run("Start Spark session (JVM)", get_spark)
    try:
        raw = timer.run("Extract CSV", extract_csv_files, spark, data_dir)
        raw["exchange_rates"] = from_pandas(spark, synthetic_rates())
        clean = timer.run("Transform + quality check clean", transform_all, spark, raw)
        mart = timer.run("Summary + rekonsiliasi mart", build_summaries, clean)
        return {layer: sum(rows.count(df) for df in frames.values())
                for layer, frames in {"raw": raw, "clean": clean, "mart": mart}.items()}
    finally:
        spark.stop()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=["pandas", "spark"], required=True)
    parser.add_argument("--mode", choices=["e2e", "compute"], required=True)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    args = parser.parse_args()

    import main as pipeline   # pakai StageTimer dan alur yang sama dengan main.py
    setup_logging(logging.WARNING)
    sampler = ResourceSampler()
    sampler.start()
    timer = pipeline.StageTimer()
    started = time.perf_counter()
    if args.mode == "e2e":
        row_counts = pipeline.ENGINES[args.engine](timer)
    else:
        row_counts = run_compute(args.engine, args.data_dir, timer)
    total = time.perf_counter() - started
    resources = sampler.stop()
    print(json.dumps({"engine": args.engine, "mode": args.mode, "data_dir": str(args.data_dir),
                      "stages": {k: round(v, 2) for k, v in timer.durations.items()},
                      "total_s": round(total, 2), "rows": row_counts, **resources}))


if __name__ == "__main__":
    main()
