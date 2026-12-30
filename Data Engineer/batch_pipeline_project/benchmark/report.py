"""Membuat tabel Markdown dari hasil benchmark (benchmark/results/*.json).

    python -m benchmark.report

Tabelnya disalin ke docs/pandas_vs_pyspark.md.
"""

import json
import sys
from pathlib import Path

RESULTS = Path(__file__).parent / "results"


def _ratio(spark: float, pandas: float) -> str:
    return f"{spark / pandas:.1f}×" if pandas else "–"


def stage_table(report: dict) -> str:
    p, s = report["summary"]["pandas"], report["summary"]["spark"]
    stages = list(dict.fromkeys(list(p["stages"]) + list(s["stages"])))
    lines = ["| Tahap | pandas (dtk) | Spark (dtk) | Spark / pandas |", "|---|---:|---:|---:|"]
    for stage in stages:
        a, b = p["stages"].get(stage), s["stages"].get(stage)
        lines.append(f"| {stage} | {'–' if a is None else f'{a:.1f}'} | {'–' if b is None else f'{b:.1f}'} | "
                     f"{_ratio(b, a) if a and b else '–'} |")
    lines.append(f"| **TOTAL** | **{p['total_s']:.1f}** | **{s['total_s']:.1f}** | **{_ratio(s['total_s'], p['total_s'])}** |")
    return "\n".join(lines)


def resource_table(report: dict) -> str:
    p, s = report["summary"]["pandas"], report["summary"]["spark"]
    rows = [("Memori puncak proses Python (MB)", "peak_python_mb"), ("Memori puncak JVM (MB)", "peak_jvm_mb"),
            ("Memori puncak total (MB)", "peak_total_mb"), ("Waktu CPU Python (dtk)", "cpu_python_s"),
            ("Waktu CPU JVM (dtk)", "cpu_jvm_s")]
    lines = ["| Sumber daya | pandas | Spark |", "|---|---:|---:|"]
    lines += [f"| {label} | {p[key]:,.0f} | {s[key]:,.0f} |" for label, key in rows]
    cpu_p, cpu_s = p["cpu_python_s"] + p["cpu_jvm_s"], s["cpu_python_s"] + s["cpu_jvm_s"]
    lines.append(f"| Waktu CPU total (dtk) | {cpu_p:,.0f} | {cpu_s:,.0f} |")
    lines.append(f"| Rata-rata core terpakai (CPU / wall time) | {cpu_p / p['total_s']:.1f} | {cpu_s / s['total_s']:.1f} |")
    return "\n".join(lines)


def scaling_table(reports: dict[int, dict]) -> str:
    lines = ["| Skala | Baris raw | pandas (dtk) | Spark (dtk) | Spark / pandas | Memori pandas (MB) | Memori Spark Python+JVM (MB) |",
             "|---:|---:|---:|---:|---:|---:|---:|"]
    for factor, report in sorted(reports.items()):
        p, s = report["summary"]["pandas"], report["summary"]["spark"]
        lines.append(f"| ×{factor} | {p['rows']['raw']:,} | {p['total_s']:.1f} | {s['total_s']:.1f} | "
                     f"{_ratio(s['total_s'], p['total_s'])} | {p['peak_total_mb']:,.0f} | {s['peak_total_mb']:,.0f} |")
    return "\n".join(lines)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Windows: cp1252 tidak kenal karakter "×"
    e2e = RESULTS / "e2e_x1.json"
    if e2e.exists():
        report = json.loads(e2e.read_text(encoding="utf-8"))
        print(f"## End-to-end ×1 (median {report['summary']['pandas']['runs']} run)\n")
        print(stage_table(report), "\n")
        print(resource_table(report), "\n")
        print("Lingkungan:", json.dumps(report["environment"], ensure_ascii=False), "\n")
    scaling = {int(f.stem.split("_x")[1]): json.loads(f.read_text(encoding="utf-8"))
               for f in RESULTS.glob("compute_x*.json")}
    if scaling:
        print("## Skalabilitas (extract + transform + summary, tanpa DB)\n")
        print(scaling_table(scaling), "\n")
        for factor, report in sorted(scaling.items()):
            print(f"### ×{factor}\n")
            print(stage_table(report), "\n")


if __name__ == "__main__":
    main()
