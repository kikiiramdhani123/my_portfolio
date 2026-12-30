"""Koneksi PostgreSQL yang dipakai engine pandas maupun Spark."""

import logging
import os

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import URL, make_url

from olist_pipeline.config import DB_CONNECT_TIMEOUT_SECONDS, ENV_FILE, PIPELINE_TABLES

logger = logging.getLogger(__name__)


def database_url() -> URL:
    """Baca DATABASE_URI dari .env. Kredensial tidak pernah ditulis di kode."""
    load_dotenv(ENV_FILE)
    uri = os.getenv("DATABASE_URI")
    if not uri:
        raise RuntimeError(f"DATABASE_URI belum diset. Cek file {ENV_FILE}")
    return make_url(uri)


def get_engine() -> Engine:
    # Tanpa connect_timeout, kalau database mati pipeline bisa menggantung >4 menit sebelum error
    return create_engine(database_url(), pool_pre_ping=True,
                         connect_args={"connect_timeout": DB_CONNECT_TIMEOUT_SECONDS})


def check_connection(engine: Engine) -> None:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    logger.info("Terhubung ke %s", engine.url.render_as_string(hide_password=True))


def validate_table(schema: str, table: str) -> None:
    if table not in PIPELINE_TABLES.get(schema, []):
        raise ValueError(f"Tabel {schema}.{table} tidak terdaftar di config.PIPELINE_TABLES")


def qualified_table(engine: Engine, schema: str, table: str) -> str:
    """Nama tabel lengkap yang sudah di-quote, khusus untuk tabel yang terdaftar.

    Nilai data selalu dikirim lewat parameter/COPY, tapi nama tabel terpaksa disusun sebagai
    string. Whitelist + quoting ini yang mencegah nama tabel dipakai untuk SQL injection.
    """
    validate_table(schema, table)
    quote = engine.dialect.identifier_preparer.quote
    return f"{quote(schema)}.{quote(table)}"
