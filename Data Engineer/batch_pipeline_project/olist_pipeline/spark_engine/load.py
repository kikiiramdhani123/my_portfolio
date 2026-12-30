"""Load versi Spark: Spark DataFrame -> PostgreSQL, tetap atomik per layer.

Spark JDBC menulis setiap partisi dengan transaksinya sendiri, jadi kalau gagal di tengah,
sebagian data sudah ter-commit. Mode "overwrite" juga men-DROP tabel beserta constraint-nya.
Karena itu alurnya dibuat begini:
  1. Spark menulis paralel ke tabel di schema staging.
  2. Satu transaksi PostgreSQL: TRUNCATE tabel target lalu INSERT ... SELECT dari staging.
     Kalau ada constraint yang dilanggar, semuanya di-rollback.
  3. Tabel staging dihapus setelah commit.
"""

import logging
from urllib.parse import urlencode

from pyspark.sql import DataFrame
from sqlalchemy import Engine, text

from olist_pipeline.config import JDBC_BATCH_SIZE, JDBC_WRITE_PARTITIONS, STAGING_SCHEMA
from olist_pipeline.db import database_url, qualified_table, validate_table
from olist_pipeline.spark_engine.extract import ROW_ID
from olist_pipeline.spark_engine.rows import count as row_count

logger = logging.getLogger(__name__)

ROWS_PER_WRITE_PARTITION = 50_000   # tabel kecil cukup satu koneksi


def jdbc_options() -> dict[str, str]:
    url = database_url()
    # reWriteBatchedInserts: tanpa ini batch 10.000 baris tetap dikirim sebagai 10.000 INSERT
    params = {"reWriteBatchedInserts": "true"}
    if "sslmode" in url.query:
        params["sslmode"] = url.query["sslmode"]
    return {
        "url": f"jdbc:postgresql://{url.host}:{url.port or 5432}/{url.database}?{urlencode(params)}",
        "user": url.username,
        "password": url.password,
        "driver": "org.postgresql.Driver",
    }


def _check_staging_schema(engine: Engine) -> None:
    with engine.connect() as conn:
        exists = conn.execute(text("SELECT 1 FROM information_schema.schemata WHERE schema_name = :s"),
                              {"s": STAGING_SCHEMA}).first()
    if not exists:
        raise RuntimeError(f"Schema '{STAGING_SCHEMA}' belum ada. Jalankan sql/00_schemas.sql dulu.")


def _write_staging(df: DataFrame, staging_table: str, rows: int, options: dict[str, str]) -> None:
    partitions = max(1, min(JDBC_WRITE_PARTITIONS, rows // ROWS_PER_WRITE_PARTITION))
    (df.repartition(partitions).write.format("jdbc").options(**options)
       .option("dbtable", staging_table)
       .option("batchsize", JDBC_BATCH_SIZE)
       .mode("overwrite")
       .save())


def load_layer(engine: Engine, schema: str, frames: dict[str, DataFrame], order: list[str]) -> None:
    """Full refresh satu layer (raw/clean/mart). Padanan load_tables di pandas_engine."""
    if set(frames) != set(order):
        raise ValueError(f"Tabel {schema} tidak lengkap/berlebih: {sorted(set(frames) ^ set(order))}")
    for table in order:
        validate_table(schema, table)
    _check_staging_schema(engine)
    quote = engine.dialect.identifier_preparer.quote
    options = jdbc_options()

    staged = {}
    for table in order:
        df = frames[table].drop(ROW_ID) if ROW_ID in frames[table].columns else frames[table]
        rows = row_count(df)
        staging_name = f"{schema}__{table}"
        _write_staging(df, f"{STAGING_SCHEMA}.{staging_name}", rows, options)
        staged[table] = (f"{quote(STAGING_SCHEMA)}.{quote(staging_name)}", df.columns, rows)

    targets = {t: qualified_table(engine, schema, t) for t in order}
    with engine.begin() as conn:
        conn.exec_driver_sql(f"TRUNCATE {', '.join(targets.values())}")
        for table in order:
            staging_table, columns, rows = staged[table]
            cols = ", ".join(quote(c) for c in columns)
            inserted = conn.exec_driver_sql(
                f"INSERT INTO {targets[table]} ({cols}) SELECT {cols} FROM {staging_table}").rowcount
            if inserted != rows:
                raise RuntimeError(f"{schema}.{table}: {inserted} baris masuk, DataFrame {rows} baris")
            logger.info("%s.%-20s : %9s baris", schema, table, f"{inserted:,}")

    # Kalau gagal sebelum sampai sini, tabel staging sengaja dibiarkan untuk debugging
    with engine.begin() as conn:
        for staging_table, _, _ in staged.values():
            conn.exec_driver_sql(f"DROP TABLE IF EXISTS {staging_table}")
