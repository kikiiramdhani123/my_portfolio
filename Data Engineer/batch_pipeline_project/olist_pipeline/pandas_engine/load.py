"""Load: simpan DataFrame ke schema raw, clean, dan mart di PostgreSQL.

Setiap layer di-refresh penuh dalam satu transaksi. Kalau ada yang gagal di tengah jalan,
semuanya di-rollback dan isi tabel kembali seperti sebelum run.
"""

import logging

import pandas as pd
from psycopg import sql
from sqlalchemy import Engine, text

from olist_pipeline.db import qualified_table, validate_table

logger = logging.getLogger(__name__)

RAW_SCHEMA = "raw"


def load_raw(engine: Engine, frames: dict[str, pd.DataFrame]) -> None:
    """TRUNCATE semua tabel raw lalu COPY.

    COPY dipakai karena jauh lebih cepat dari INSERT biasa untuk 1 juta baris geolocation.
    """
    for table in frames:
        validate_table(RAW_SCHEMA, table)
    tables = sql.SQL(", ").join(sql.Identifier(RAW_SCHEMA, t) for t in frames)

    with engine.begin() as conn:
        # COPY tidak ada di SQLAlchemy, jadi pakai cursor psycopg langsung
        with conn.connection.dbapi_connection.cursor() as cur:
            cur.execute(sql.SQL("TRUNCATE {}").format(tables))

            for table, df in frames.items():
                # _loaded_at sengaja tidak disebut supaya terisi DEFAULT now()
                copy_stmt = sql.SQL("COPY {} ({}) FROM STDIN").format(
                    sql.Identifier(RAW_SCHEMA, table),
                    sql.SQL(", ").join(map(sql.Identifier, df.columns)),
                )
                rows = df.astype(object).where(df.notna(), None).itertuples(index=False, name=None)
                with cur.copy(copy_stmt) as copy:
                    for row in rows:
                        copy.write_row(row)

                if cur.rowcount != len(df):
                    raise RuntimeError(
                        f"{RAW_SCHEMA}.{table}: {cur.rowcount} baris masuk, sumber {len(df)} baris"
                    )
                logger.info("%s.%-20s : %9s baris", RAW_SCHEMA, table, f"{cur.rowcount:,}")


def load_tables(engine: Engine, schema: str, frames: dict[str, pd.DataFrame], order: list[str]) -> None:
    """TRUNCATE lalu INSERT untuk layer clean/mart, mengikuti urutan foreign key.

    TRUNCATE sengaja tanpa CASCADE supaya tabel lain di luar daftar tidak ikut terhapus diam-diam.
    to_sql pakai "append" karena "replace" akan men-DROP tabel beserta constraint-nya.
    """
    if set(frames) != set(order):
        raise ValueError(f"Tabel {schema} tidak lengkap/berlebih: {sorted(set(frames) ^ set(order))}")

    qualified = {table: qualified_table(engine, schema, table) for table in order}

    with engine.begin() as conn:
        conn.exec_driver_sql(f"TRUNCATE {', '.join(qualified.values())}")
        for table in order:
            df = frames[table]
            df.to_sql(table, conn, schema=schema, if_exists="append", index=False, chunksize=10_000)

            loaded = conn.execute(text(f"SELECT COUNT(*) FROM {qualified[table]}")).scalar_one()
            if loaded != len(df):
                raise RuntimeError(f"{schema}.{table}: {loaded} baris masuk, DataFrame {len(df)} baris")
            logger.info("%s.%-20s : %9s baris", schema, table, f"{loaded:,}")


if __name__ == "__main__":
    # cek koneksi dan jumlah tabel per schema: python -m olist_pipeline.pandas_engine.load
    from olist_pipeline.config import setup_logging
    from olist_pipeline.db import check_connection, get_engine

    setup_logging()
    engine = get_engine()
    check_connection(engine)
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT table_schema, COUNT(*)
            FROM information_schema.tables
            WHERE table_schema IN ('raw', 'clean', 'mart')
            GROUP BY table_schema
            ORDER BY table_schema
        """)).all()
    for schema, total in rows:
        logger.info("schema %-5s : %d tabel", schema, total)
