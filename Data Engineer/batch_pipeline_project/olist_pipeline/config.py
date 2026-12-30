"""Semua pengaturan pipeline: path, sumber data, API, aturan validasi, dan Spark."""

import logging
from pathlib import Path

import pandas as pd

# pandas 3 otomatis pakai PyArrow untuk kolom string kalau pyarrow terpasang (dibutuhkan Spark).
# Di pipeline ini Arrow malah 2x lebih lambat karena Series.isin di string Arrow jauh lebih lambat.
# Detailnya ada di docs/pandas_vs_pyspark.md.
pd.set_option("mode.string_storage", "python")

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_DIR / "data"
ENV_FILE = PROJECT_DIR / ".env"
DB_CONNECT_TIMEOUT_SECONDS = 10

# key = nama tabel di schema raw, columns = header CSV yang wajib ada (urutannya juga)
CSV_SOURCES = {
    "customers": {
        "file": "olist_customers_dataset.csv",
        "columns": ["customer_id", "customer_unique_id", "customer_zip_code_prefix",
                    "customer_city", "customer_state"],
    },
    "geolocation": {
        "file": "olist_geolocation_dataset.csv",
        "columns": ["geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng",
                    "geolocation_city", "geolocation_state"],
    },
    "orders": {
        "file": "olist_orders_dataset.csv",
        "columns": ["order_id", "customer_id", "order_status", "order_purchase_timestamp",
                    "order_approved_at", "order_delivered_carrier_date",
                    "order_delivered_customer_date", "order_estimated_delivery_date"],
    },
    "order_items": {
        "file": "olist_order_items_dataset.csv",
        "columns": ["order_id", "order_item_id", "product_id", "seller_id",
                    "shipping_limit_date", "price", "freight_value"],
    },
    "order_payments": {
        "file": "olist_order_payments_dataset.csv",
        "columns": ["order_id", "payment_sequential", "payment_type",
                    "payment_installments", "payment_value"],
    },
    "order_reviews": {
        "file": "olist_order_reviews_dataset.csv",
        "columns": ["review_id", "order_id", "review_score", "review_comment_title",
                    "review_comment_message", "review_creation_date",
                    "review_answer_timestamp"],
    },
    "products": {
        "file": "olist_products_dataset.csv",
        "columns": ["product_id", "product_category_name", "product_name_lenght",
                    "product_description_lenght", "product_photos_qty", "product_weight_g",
                    "product_length_cm", "product_height_cm", "product_width_cm"],
    },
    "sellers": {
        "file": "olist_sellers_dataset.csv",
        "columns": ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"],
    },
    "category_translation": {
        "file": "product_category_name_translation.csv",
        "columns": ["product_category_name", "product_category_name_english"],
    },
}

# Frankfurter API, gratis dan tanpa API key
EXCHANGE_RATE_API_URL = "https://api.frankfurter.dev/v1"
BASE_CURRENCY = "BRL"
QUOTE_CURRENCY = "USD"
API_TIMEOUT_SECONDS = 30
API_MAX_RETRIES = 3
API_BACKOFF_SECONDS = 2
# Order pertama jatuh di hari Minggu (tidak ada kurs), jadi ambil kurs beberapa hari sebelumnya
# supaya forward fill punya nilai awal.
EXCHANGE_RATE_LOOKBACK_DAYS = 7

BRAZIL_BOUNDS = {"lat_min": -33.75, "lat_max": 5.27, "lng_min": -73.99, "lng_max": -34.79}
BRAZIL_STATES = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA",
    "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO",
}
ORDER_STATUSES = {"created", "approved", "invoiced", "processing", "shipped", "delivered",
                  "canceled", "unavailable"}
NON_REVENUE_STATUSES = {"canceled", "unavailable"}
PAYMENT_TYPES = {"credit_card", "boleto", "voucher", "debit_card"}
MAX_SHIPPING_LIMIT_DAYS = 90   # p99.9 di data asli cuma 36 hari

UNKNOWN_CATEGORY = "unknown"
# kategori yang tidak ada di file terjemahan Kaggle
CATEGORY_TRANSLATION_OVERRIDES = {
    "pc_gamer": "pc_gamer",
    "portateis_cozinha_e_preparadores_de_alimentos": "portable_kitchen_food_processors",
    UNKNOWN_CATEGORY: UNKNOWN_CATEGORY,
}
CITY_ABBREVIATIONS = {"sbc": "sao bernardo do campo"}

# Urutan key = urutan load (tabel induk dulu, baru anak)
CLEAN_PRIMARY_KEYS = {
    "category_translation": ["category_name"],
    "geolocation": ["zip_code_prefix"],
    "customers": ["customer_id"],
    "sellers": ["seller_id"],
    "products": ["product_id"],
    "exchange_rates": ["rate_date"],
    "orders": ["order_id"],
    "order_items": ["order_id", "order_item_id"],
    "order_payments": ["order_id", "payment_sequential"],
    "order_reviews": ["review_id", "order_id"],
}
CLEAN_LOAD_ORDER = list(CLEAN_PRIMARY_KEYS)

MART_PRIMARY_KEYS = {
    "daily_sales": ["sales_date"],
    "monthly_category_sales": ["sales_month", "category_name_english"],
    "seller_performance": ["seller_id"],
    "state_delivery_summary": ["customer_state"],
}
MART_LOAD_ORDER = list(MART_PRIMARY_KEYS)

RAW_TABLES = [*CSV_SOURCES, "exchange_rates"]

# Daftar tabel yang boleh ditulis pipeline. Nama tabel di SQL dinamis (TRUNCATE, COPY, dll.)
# tidak bisa dikirim sebagai parameter, jadi dicek ke daftar ini dulu (lihat db.qualified_table).
PIPELINE_TABLES = {"raw": RAW_TABLES, "clean": CLEAN_LOAD_ORDER, "mart": MART_LOAD_ORDER}

SPARK_MASTER = "local[*]"
SPARK_DRIVER_MEMORY = "4g"
# Default 200 partisi terlalu banyak untuk ~1,5 juta baris, overhead task-nya lebih besar dari kerjanya
SPARK_SHUFFLE_PARTITIONS = 16
JARS_DIR = PROJECT_DIR / "jars"
# Driver JDBC diunduh langsung dari Maven Central dan dicek SHA-256-nya.
# Tidak pakai spark.jars.packages karena di Windows butuh winutils.exe.
JDBC_DRIVER_VERSION = "42.7.7"
JDBC_DRIVER_SHA256 = "157963d60ae66d607e09466e8c0cdf8087e9cb20d0159899ffca96bca2528460"
JDBC_DRIVER_URL = (f"https://repo1.maven.org/maven2/org/postgresql/postgresql/{JDBC_DRIVER_VERSION}/"
                   f"postgresql-{JDBC_DRIVER_VERSION}.jar")
JDBC_BATCH_SIZE = 10_000
JDBC_WRITE_PARTITIONS = 4
STAGING_SCHEMA = "staging"

LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(level=level, format=LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
