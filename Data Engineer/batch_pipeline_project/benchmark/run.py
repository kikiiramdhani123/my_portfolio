"""Menjalankan benchmark beberapa kali (tiap run proses baru) dan menyimpan hasilnya ke JSON.

    python -m benchmark.run --mode e2e --repeat 3 --out benchmark/results/e2e_x1.json
    python -m benchmark.run --mode compute --data-dir benchmark/data_x3 --repeat 1 --out benchmark/results/compute_x3.json

Engine dijalankan bergantian (pandas, spark, pandas, ...) supaya kondisi mesin yang berubah selama
benchmark (suhu CPU, proses lain) tidak menguntungkan salah satu engine.
"""

import argparse
import json
import platform
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import psutil

from olist_pipeline.config import DATA_DIR


def environment() -> dict:
    import pandas
    import pyspark
    java = subprocess.run(["java", "-version"], capture_output=True, text=True).stderr.splitlines()
    return {
        "date": datetime.now().isoformat(timespec="seconds"),
        "os": platform.platform(), "cpu": platform.processor(),
        "logical_cores": psutil.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 1024 ** 3, 1),
        "python": platform.python_version(), "pandas": pandas.__version__, "pyspark": pyspark.__version__,
        "java": java[0] if java else None,
    }


def run_once(engine: str, mode: str, data_dir: Path) -> dict:
    command = [sys.executable, "-m", "benchmark.measure", "--engine", engine, "--mode", mode, "--data-dir", str(data_dir)]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = [line for line in result.stdout.splitlines() if line.startswith("{")]
    if result.returncode != 0 or not lines:
        raise RuntimeError(f"{engine}/{mode} gagal (exit {result.returncode}):\n{result.stderr[-3000:]}")
    return json.loads(lines[-1])


def summarize(runs: list[dict]) -> dict:
    """Median per metrik, supaya satu run yang kebetulan lambat tidak merusak hasil."""
    first = runs[0]
    return {
        "engine": first["engine"], "runs": len(runs), "rows": first["rows"],
        "stages": {s: statistics.median(r["stages"][s] for r in runs) for s in first["stages"]},
        **{k: statistics.median(r[k] for r in runs) for k in
           ["total_s", "peak_python_mb", "peak_jvm_mb", "peak_total_mb", "cpu_python_s", "cpu_jvm_s"]},
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Windows: cp1252 tidak kenal karakter "×"
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["e2e", "compute"], required=True)
    parser.add_argument("--engines", nargs="+", default=["pandas", "spark"])
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    runs: dict[str, list[dict]] = {engine: [] for engine in args.engines}
    for i in range(args.repeat):
        for engine in args.engines:
            result = run_once(engine, args.mode, args.data_dir)
            runs[engine].append(result)
            print(f"[{i + 1}/{args.repeat}] {engine:6} {result['total_s']:7.1f} s | "
                  f"puncak memori {result['peak_total_mb']:,} MB", flush=True)

    report = {"environment": environment(), "mode": args.mode, "data_dir": args.data_dir.name,
              "summary": {engine: summarize(r) for engine, r in runs.items()}, "runs": runs}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Hasil disimpan ke {args.out}")


if __name__ == "__main__":
    main()
