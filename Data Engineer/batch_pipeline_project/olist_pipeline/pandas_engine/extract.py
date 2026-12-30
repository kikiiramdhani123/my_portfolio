"""Extract: baca CSV Olist dan ambil kurs BRL->USD dari Frankfurter API.

Data diambil apa adanya sebagai teks. Pembersihan dikerjakan di transform.
"""

import logging
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

from olist_pipeline.config import (
    API_BACKOFF_SECONDS,
    API_MAX_RETRIES,
    API_TIMEOUT_SECONDS,
    BASE_CURRENCY,
    CSV_SOURCES,
    DATA_DIR,
    EXCHANGE_RATE_API_URL,
    EXCHANGE_RATE_LOOKBACK_DAYS,
    QUOTE_CURRENCY,
)

logger = logging.getLogger(__name__)


def extract_csv_files(data_dir: Path = DATA_DIR) -> dict[str, pd.DataFrame]:
    frames = {}
    for table, source in CSV_SOURCES.items():
        path = data_dir / source["file"]
        if not path.exists():
            raise FileNotFoundError(f"File sumber tidak ditemukan: {path}")

        df = pd.read_csv(
            path,
            dtype=str,               # supaya zip "01037" tidak jadi 1037
            encoding="utf-8-sig",    # file terjemahan kategori pakai BOM
            keep_default_na=False,   # teks "NA" tetap teks, hanya sel kosong yang jadi NaN
            na_values=[""],
        )

        expected = source["columns"]
        if list(df.columns) != expected:
            missing = sorted(set(expected) - set(df.columns))
            extra = sorted(set(df.columns) - set(expected))
            raise ValueError(
                f"Kolom {source['file']} tidak sesuai. Hilang: {missing}, tidak dikenal: {extra}"
            )

        logger.info("%-22s : %9s baris  (%s)", table, f"{len(df):,}", source["file"])
        frames[table] = df
    return frames


def _get_with_retry(url: str, params: dict) -> dict:
    """GET JSON dengan retry dan exponential backoff.

    Yang di-retry cuma error sementara (timeout, koneksi putus, HTTP 5xx).
    HTTP 4xx artinya request-nya yang salah, jadi langsung gagal.
    """
    for attempt in range(API_MAX_RETRIES + 1):
        try:
            response = requests.get(url, params=params, timeout=API_TIMEOUT_SECONDS)
            if response.status_code < 500:
                response.raise_for_status()
                return response.json()
            error = f"HTTP {response.status_code}"
        except (requests.ConnectionError, requests.Timeout) as exc:
            error = type(exc).__name__

        if attempt == API_MAX_RETRIES:
            raise RuntimeError(f"API gagal setelah {API_MAX_RETRIES} retry ({error}): {url}")
        wait = API_BACKOFF_SECONDS * 2 ** attempt
        logger.warning("Request gagal (%s), retry %d/%d dalam %d detik",
                       error, attempt + 1, API_MAX_RETRIES, wait)
        time.sleep(wait)


def extract_exchange_rates(start: date, end: date) -> pd.DataFrame:
    """Kurs harian BASE->QUOTE. API hanya mengembalikan hari kerja."""
    url = f"{EXCHANGE_RATE_API_URL}/{start:%Y-%m-%d}..{end:%Y-%m-%d}"
    payload = _get_with_retry(url, params={"base": BASE_CURRENCY, "symbols": QUOTE_CURRENCY})

    rates = payload.get("rates") if isinstance(payload, dict) else None
    if not isinstance(rates, dict) or not rates:
        raise RuntimeError(f"Respons API tidak berisi data kurs: {url}")

    rows = []
    for day, values in sorted(rates.items()):
        if not isinstance(values, dict) or QUOTE_CURRENCY not in values:
            raise RuntimeError(f"Format kurs tanggal {day} tidak dikenali: {values!r}")
        rows.append((day, BASE_CURRENCY, QUOTE_CURRENCY, str(values[QUOTE_CURRENCY])))

    df = pd.DataFrame(rows, columns=["rate_date", "base_currency", "quote_currency", "rate"])
    logger.info("%-22s : %9s baris  (Frankfurter API %s..%s)",
                "exchange_rates", f"{len(df):,}", start, end)
    return df


def get_order_date_range(orders: pd.DataFrame) -> tuple[date, date]:
    purchase = pd.to_datetime(orders["order_purchase_timestamp"])
    start = purchase.min().date() - timedelta(days=EXCHANGE_RATE_LOOKBACK_DAYS)
    return start, purchase.max().date()


def extract_all(data_dir: Path = DATA_DIR) -> dict[str, pd.DataFrame]:
    frames = extract_csv_files(data_dir)
    start, end = get_order_date_range(frames["orders"])
    frames["exchange_rates"] = extract_exchange_rates(start, end)
    return frames


if __name__ == "__main__":
    from olist_pipeline.config import setup_logging

    setup_logging()
    for name, frame in extract_all().items():
        print(f"\n=== {name} ===")
        print(frame.head(3).to_string())
