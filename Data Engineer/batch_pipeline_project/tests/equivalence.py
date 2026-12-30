"""Membandingkan output engine pandas dan Spark sel per sel.

Angka dibandingkan pakai toleransi karena pandas memakai float64 sedangkan Spark DecimalType,
dan cara pembulatannya beda (numpy half-to-even, Spark HALF_UP).
"""

from dataclasses import dataclass

import pandas as pd

# Kolom hasil ROUND(x, 2) boleh beda 1 sen (0,125 jadi 0,12 di numpy, 0,13 di Spark)
DEFAULT_TOLERANCE = 1e-9
ROUNDED_2 = 0.01 + 1e-9
ROUNDED_4 = 0.0001 + 1e-12
TOLERANCES = {
    "response_hours": ROUNDED_2, "avg_review_score": ROUNDED_2, "avg_delivery_days": ROUNDED_2,
    "avg_item_price_brl": ROUNDED_2, "avg_order_value_brl": ROUNDED_2, "total_revenue_usd": ROUNDED_2,
    "late_delivery_rate": ROUNDED_4,
}


@dataclass
class ColumnDiff:
    column: str
    mismatches: int                    # di luar toleransi, harus 0
    max_abs_diff: float | None = None
    differing: int = 0                 # termasuk yang masih dalam toleransi


def _normalize(series: pd.Series) -> pd.Series:
    values = series.astype(object).where(series.notna(), None)
    non_null = [v for v in values if v is not None]
    sample = non_null[0] if non_null else None
    if sample is None:
        return values
    if isinstance(sample, bool):
        return values.map(lambda v: None if v is None else bool(v))
    if hasattr(sample, "year"):   # date, datetime, Timestamp
        return pd.to_datetime(values)
    if isinstance(sample, str):
        return values
    return pd.to_numeric(values.map(lambda v: None if v is None else float(v)))


def compare_frames(expected: pd.DataFrame, actual: pd.DataFrame, key: list[str]) -> list[ColumnDiff]:
    """Daftar kolom yang berbeda. Kosong berarti identik."""
    if list(expected.columns) != list(actual.columns):
        return [ColumnDiff(f"kolom berbeda: {list(expected.columns)} vs {list(actual.columns)}", -1)]
    if len(expected) != len(actual):
        return [ColumnDiff(f"jumlah baris {len(expected)} vs {len(actual)}", -1)]

    e = expected.apply(_normalize).sort_values(key, kind="stable").reset_index(drop=True)
    a = actual.apply(_normalize).sort_values(key, kind="stable").reset_index(drop=True)
    diffs = []
    for column in expected.columns:
        x, y = e[column], a[column]
        null_mismatch = x.isna() != y.isna()
        if pd.api.types.is_float_dtype(x) or pd.api.types.is_float_dtype(y):
            delta = (x.astype(float) - y.astype(float)).abs()
            bad = null_mismatch | (delta > TOLERANCES.get(column, DEFAULT_TOLERANCE))
            if bad.any() or (delta > 0).any():
                diffs.append(ColumnDiff(column, int(bad.sum()), float(delta.max()), int((delta > 0).sum())))
        else:
            bad = null_mismatch | (x.notna() & y.notna() & (x != y))
            if bad.any():
                diffs.append(ColumnDiff(column, int(bad.sum()), differing=int(bad.sum())))
    return diffs


def failures(diffs: list[ColumnDiff]) -> list[ColumnDiff]:
    """Hanya perbedaan yang di luar toleransi."""
    return [d for d in diffs if d.mismatches != 0]
