"""Extract versi Spark: CSV -> Spark DataFrame (semua kolom string) + kurs dari API.

Pemanggilan API memakai fungsi dari pandas_engine. Itu bukan pekerjaan data paralel,
jadi tidak ada untungnya ditulis ulang pakai Spark.
"""

import csv
import logging
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

from olist_pipeline.config import CSV_SOURCES, DATA_DIR, EXCHANGE_RATE_LOOKBACK_DAYS
from olist_pipeline.pandas_engine.extract import extract_exchange_rates
from olist_pipeline.spark_engine import rows

logger = logging.getLogger(__name__)

# Spark tidak punya urutan baris seperti index pandas. Kolom ini menyimpan urutan baris di file
# supaya aturan "simpan duplikat yang pertama" hasilnya selalu sama.
ROW_ID = "_row_id"
TS_FORMAT = "yyyy-MM-dd HH:mm:ss"


def _read_header(path: Path) -> list[str]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return next(csv.reader(fh))


def from_pandas(spark: SparkSession, df: pd.DataFrame) -> DataFrame:
    schema = StructType([StructField(c, StringType()) for c in df.columns])
    values = df.astype(object).where(df.notna(), None)
    return spark.createDataFrame(values, schema=schema).withColumn(ROW_ID, F.monotonically_increasing_id())


def extract_csv_files(spark: SparkSession, data_dir: Path = DATA_DIR) -> dict[str, DataFrame]:
    frames = {}
    for table, source in CSV_SOURCES.items():
        path = data_dir / source["file"]
        if not path.exists():
            raise FileNotFoundError(f"File sumber tidak ditemukan: {path}")
        expected = source["columns"]
        header = _read_header(path)
        if header != expected:
            missing, extra = sorted(set(expected) - set(header)), sorted(set(header) - set(expected))
            raise ValueError(f"Kolom {source['file']} tidak sesuai. Hilang: {missing}, tidak dikenal: {extra}")

        df = spark.read.csv(
            str(path),
            schema=StructType([StructField(c, StringType()) for c in expected]),
            header=True,
            # Komentar review berisi baris baru dan "". Tanpa multiLine + escape, Spark membaca
            # 104.162 baris review (seharusnya 99.224) tanpa error sama sekali.
            multiLine=True,
            escape='"',
            mode="FAILFAST",
        )
        # Spark membaca "" sebagai string kosong, pandas menganggapnya NaN. Disamakan di sini.
        df = df.select(*[F.when(F.col(c) == "", None).otherwise(F.col(c)).alias(c) for c in expected])
        # multiLine membuat 1 file = 1 partisi, jadi ID ini sama dengan urutan baris di file.
        # cache karena raw dipakai dua kali (load raw dan transform).
        df = df.withColumn(ROW_ID, F.monotonically_increasing_id()).cache()
        logger.info("%-22s : %9s baris  (%s)", table, f"{rows.count(df):,}", source["file"])
        frames[table] = df
    return frames


def get_order_date_range(orders: DataFrame) -> tuple[date, date]:
    purchase = F.try_to_timestamp(F.col("order_purchase_timestamp"), F.lit(TS_FORMAT))
    row = orders.agg(F.min(purchase).alias("start"), F.max(purchase).alias("end")).first()
    return row["start"].date() - timedelta(days=EXCHANGE_RATE_LOOKBACK_DAYS), row["end"].date()


def extract_all(spark: SparkSession, data_dir: Path = DATA_DIR) -> dict[str, DataFrame]:
    frames = extract_csv_files(spark, data_dir)
    start, end = get_order_date_range(frames["orders"])
    frames["exchange_rates"] = from_pandas(spark, extract_exchange_rates(start, end)).cache()
    return frames
