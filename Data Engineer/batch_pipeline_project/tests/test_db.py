import pytest
from sqlalchemy import create_engine

import olist_pipeline.db as db


@pytest.fixture
def engine():
    # create_engine tidak langsung konek, jadi aman dipakai tanpa database
    return create_engine("postgresql+psycopg://user:secret@localhost/olist")


def test_registered_table_is_quoted(engine):
    assert db.qualified_table(engine, "clean", "orders") == "clean.orders"
    assert db.qualified_table(engine, "raw", "exchange_rates") == "raw.exchange_rates"


@pytest.mark.parametrize("schema, table", [
    ("clean", "orders; DROP TABLE clean.customers; --"),
    ("clean", 'orders" CASCADE --'),
    ("public", "orders"),
    ("raw", "daily_sales"),
])
def test_unregistered_table_is_rejected(engine, schema, table):
    with pytest.raises(ValueError, match="tidak terdaftar"):
        db.qualified_table(engine, schema, table)


def test_missing_database_uri_fails_clearly(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URI", raising=False)
    monkeypatch.setattr(db, "ENV_FILE", tmp_path / ".env")
    with pytest.raises(RuntimeError, match="DATABASE_URI belum diset"):
        db.database_url()


def test_password_not_shown_in_logged_url(engine):
    assert "secret" not in engine.url.render_as_string(hide_password=True)
