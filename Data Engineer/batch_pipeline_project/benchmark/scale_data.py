"""Membuat dataset Olist yang diperbesar N kali untuk uji skalabilitas.

    python -m benchmark.scale_data --factor 3 --out benchmark/data_x3

Salinan ke-k dapat ID baru (digit hex pertama di-XOR dengan k), jadi ID tetap 32 karakter hex, unik,
dan relasi antar tabel tetap utuh. Geolocation disalin apa adanya supaya deduplikasi ikut diuji.
"""

import argparse
import logging
import time
from pathlib import Path

import pandas as pd

from olist_pipeline.config import CSV_SOURCES, DATA_DIR, setup_logging
from olist_pipeline.pandas_engine.extract import extract_csv_files

logger = logging.getLogger(__name__)

ID_COLUMNS = {
    "customers": ["customer_id", "customer_unique_id"],
    "orders": ["order_id", "customer_id"],
    "order_items": ["order_id", "product_id", "seller_id"],
    "order_payments": ["order_id"],
    "order_reviews": ["review_id", "order_id"],
    "products": ["product_id"],
    "sellers": ["seller_id"],
}
MAX_FACTOR = 16   # XOR 1 digit hex cuma bisa 16 salinan unik


def _remap(ids: pd.Series, copy: int) -> pd.Series:
    first = ids.str[0].map(lambda c: f"{int(c, 16) ^ copy:x}", na_action="ignore")
    return first + ids.str[1:]


def scale(factor: int, out_dir: Path, source_dir: Path = DATA_DIR) -> None:
    if not 1 <= factor <= MAX_FACTOR:
        raise ValueError(f"factor harus 1–{MAX_FACTOR}")
    out_dir.mkdir(parents=True, exist_ok=True)
    raw = extract_csv_files(source_dir)
    for table, source in CSV_SOURCES.items():
        df = raw[table]
        if table in ID_COLUMNS:
            copies = [df.assign(**{c: _remap(df[c], k) for c in ID_COLUMNS[table]}) for k in range(factor)]
        elif table == "geolocation":
            copies = [df] * factor
        else:
            copies = [df]   # tabel terjemahan kategori tidak perlu diperbesar
        scaled = pd.concat(copies, ignore_index=True)
        scaled.to_csv(out_dir / source["file"], index=False)
        logger.info("%-22s : %10s baris", table, f"{len(scaled):,}")


if __name__ == "__main__":
    setup_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("--factor", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    started = time.perf_counter()
    scale(args.factor, args.out)
    logger.info("selesai dalam %.1f detik, hasil di %s", time.perf_counter() - started, args.out)
