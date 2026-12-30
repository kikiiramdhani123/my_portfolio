"""Menjalankan pipeline Olist: extract -> load raw -> transform -> load clean -> summary -> load mart.

    python main.py                  # engine pandas (default)
    python main.py --engine spark   # engine PySpark, butuh Java 17+

Exit code 0 kalau sukses, 1 kalau gagal, supaya bisa dibaca scheduler (cron, Airflow, Task Scheduler).
"""

import argparse
import io
import logging
import sys
import time
from collections.abc import Callable
from typing import Any

from olist_pipeline.config import CLEAN_LOAD_ORDER, MART_LOAD_ORDER, RAW_TABLES, setup_logging
from olist_pipeline.db import check_connection, get_engine
from olist_pipeline.pandas_engine.extract import extract_all
from olist_pipeline.pandas_engine.load import load_raw, load_tables
from olist_pipeline.pandas_engine.quality import DataQualityError
from olist_pipeline.pandas_engine.summary import build_summaries
from olist_pipeline.pandas_engine.transform import transform_all

logger = logging.getLogger("pipeline")


class StageTimer:
    """Menjalankan satu tahap pipeline sambil mencatat durasinya."""

    def __init__(self) -> None:
        self.durations: dict[str, float] = {}

    def run(self, name: str, func: Callable[..., Any], *args: Any) -> Any:
        logger.info("=== [%d] %s ===", len(self.durations) + 1, name)
        start = time.perf_counter()
        try:
            return func(*args)
        finally:
            self.durations[name] = time.perf_counter() - start
            logger.info("--- %s: %.1f detik", name, self.durations[name])


def _total_rows(frames: dict) -> int:
    return sum(len(df) for df in frames.values())


def run_pipeline(timer: StageTimer) -> dict[str, int]:
    engine = get_engine()
    # cek koneksi dulu supaya kalau database mati, gagalnya sebelum membaca CSV
    timer.run("Cek koneksi database", check_connection, engine)

    raw = timer.run("Extract (CSV + API)", extract_all)
    timer.run("Load raw", load_raw, engine, raw)
    clean = timer.run("Transform + quality check clean", transform_all, raw)
    timer.run("Load clean", load_tables, engine, "clean", clean, CLEAN_LOAD_ORDER)
    mart = timer.run("Summary + rekonsiliasi mart", build_summaries, clean)
    timer.run("Load mart", load_tables, engine, "mart", mart, MART_LOAD_ORDER)
    return {"raw": _total_rows(raw), "clean": _total_rows(clean), "mart": _total_rows(mart)}


def run_spark_pipeline(timer: StageTimer) -> dict[str, int]:
    # import di dalam fungsi supaya engine pandas tetap bisa jalan tanpa Java/PySpark
    from olist_pipeline.spark_engine import rows as spark_rows
    from olist_pipeline.spark_engine.extract import extract_all as spark_extract_all
    from olist_pipeline.spark_engine.load import load_layer
    from olist_pipeline.spark_engine.session import get_spark
    from olist_pipeline.spark_engine.summary import build_summaries as spark_build_summaries
    from olist_pipeline.spark_engine.transform import transform_all as spark_transform_all

    engine = get_engine()
    timer.run("Cek koneksi database", check_connection, engine)
    spark = timer.run("Start Spark session (JVM)", get_spark)
    try:
        raw = timer.run("Extract (CSV + API)", spark_extract_all, spark)
        timer.run("Load raw", load_layer, engine, "raw", raw, RAW_TABLES)
        clean = timer.run("Transform + quality check clean", spark_transform_all, spark, raw)
        timer.run("Load clean", load_layer, engine, "clean", clean, CLEAN_LOAD_ORDER)
        mart = timer.run("Summary + rekonsiliasi mart", spark_build_summaries, clean)
        timer.run("Load mart", load_layer, engine, "mart", mart, MART_LOAD_ORDER)
        return {layer: sum(spark_rows.count(df) for df in frames.values())
                for layer, frames in {"raw": raw, "clean": clean, "mart": mart}.items()}
    finally:
        spark.stop()


ENGINES = {"pandas": run_pipeline, "spark": run_spark_pipeline}


def main(argv: list[str] | None = None) -> int:
    # Di Windows, output yang diarahkan ke file/pipe pakai cp1252 dan bisa crash saat mencetak
    # nama kota beraksen di log.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Pipeline batch Olist: CSV + API -> PostgreSQL (raw, clean, mart)")
    parser.add_argument("--engine", choices=list(ENGINES), default="pandas",
                        help="engine pengolahan data (default: pandas, lebih cepat untuk ukuran data ini)")
    args = parser.parse_args(argv)

    setup_logging()
    timer = StageTimer()
    started = time.perf_counter()
    logger.info("Pipeline Olist dimulai (engine: %s)", args.engine)

    try:
        rows = ENGINES[args.engine](timer)
    except DataQualityError as exc:
        logger.error("Pipeline DIHENTIKAN oleh data quality check: %s", exc)
        logger.error("Layer yang belum di-load tidak berubah (isi run sebelumnya tetap utuh).")
        return 1
    except Exception:
        logger.exception("Pipeline GAGAL di tahap '%s'", list(timer.durations)[-1] if timer.durations else "setup")
        return 1

    logger.info("=" * 60)
    logger.info("RINGKASAN RUN (engine: %s)", args.engine)
    for name, seconds in timer.durations.items():
        logger.info("  %-35s %7.1f detik", name, seconds)
    logger.info("  %-35s %7.1f detik", "TOTAL", time.perf_counter() - started)
    logger.info("  Baris dimuat: raw %s | clean %s | mart %s",
                f"{rows['raw']:,}", f"{rows['clean']:,}", f"{rows['mart']:,}")
    logger.info("Pipeline SUKSES")
    return 0


if __name__ == "__main__":
    sys.exit(main())
