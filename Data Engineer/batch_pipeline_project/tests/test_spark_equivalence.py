"""Engine Spark harus menghasilkan data yang sama dengan engine pandas, dan quality check-nya
harus menangkap anomali yang sama.

Butuh Java 17+ dan cukup lama (~5 menit). Lewati dengan: pytest -m "not spark"
"""

import shutil

import pandas as pd
import pytest

from olist_pipeline.config import CLEAN_PRIMARY_KEYS, DATA_DIR, MART_PRIMARY_KEYS
from equivalence import compare_frames, failures
from test_quality import CLEAN_MUTATIONS, MART_MUTATIONS, mutated
from olist_pipeline.pandas_engine.quality import DataQualityError

pytestmark = [
    pytest.mark.spark,
    pytest.mark.skipif(shutil.which("java") is None, reason="Java tidak ditemukan (dibutuhkan PySpark)"),
]


@pytest.fixture(scope="session")
def spark():
    from olist_pipeline.spark_engine.session import get_spark
    session = get_spark(app_name="olist-tests", master="local[2]", driver_memory="2g")
    yield session
    session.stop()


@pytest.fixture(scope="session")
def spark_sample(spark):
    from sample_data import build_raw_sample
    from olist_pipeline.spark_engine.extract import from_pandas
    from olist_pipeline.spark_engine.summary import build_summaries
    from olist_pipeline.spark_engine.transform import transform_all

    clean = transform_all(spark, {name: from_pandas(spark, df) for name, df in build_raw_sample().items()})
    return clean, build_summaries(clean)


def to_spark(spark, frames: dict[str, pd.DataFrame], reference: dict[str, pd.DataFrame]) -> dict:
    """Spark tidak bisa menebak schema dari DataFrame kosong, jadi pakai schema versi sebelum dimutasi."""
    return {name: spark.createDataFrame(df, schema=spark.createDataFrame(reference[name]).schema if df.empty else None)
            for name, df in frames.items()}


@pytest.mark.parametrize("table", list(CLEAN_PRIMARY_KEYS))
def test_clean_tables_identical(spark_sample, clean_sample, table):
    diffs = compare_frames(clean_sample[table], spark_sample[0][table].toPandas(), CLEAN_PRIMARY_KEYS[table])
    assert diffs == [], diffs


@pytest.mark.parametrize("table", list(MART_PRIMARY_KEYS))
def test_mart_tables_identical(spark_sample, mart_sample, table):
    diffs = compare_frames(mart_sample[table], spark_sample[1][table].toPandas(), MART_PRIMARY_KEYS[table])
    assert diffs == [], diffs


@pytest.mark.parametrize("name", CLEAN_MUTATIONS)
def test_spark_clean_anomaly_is_caught(spark, clean_sample, name):
    from olist_pipeline.spark_engine.quality import validate_clean
    table, func = CLEAN_MUTATIONS[name]
    with pytest.raises(DataQualityError):
        validate_clean(to_spark(spark, mutated(clean_sample, table, func), clean_sample))


@pytest.mark.parametrize("name", MART_MUTATIONS)
def test_spark_mart_anomaly_is_caught(spark, clean_sample, mart_sample, name):
    from olist_pipeline.spark_engine.quality import validate_summaries
    table, func = MART_MUTATIONS[name]
    with pytest.raises(DataQualityError):
        validate_summaries(to_spark(spark, mutated(mart_sample, table, func), mart_sample),
                           to_spark(spark, clean_sample, clean_sample))


@pytest.mark.slow
@pytest.mark.skipif(not (DATA_DIR / "olist_orders_dataset.csv").exists(), reason="dataset Olist tidak ada di data/")
def test_full_dataset_equivalent(spark):
    """Dataset lengkap: 14 tabel pandas vs Spark dibandingkan sel per sel."""
    from olist_pipeline.pandas_engine.extract import extract_csv_files
    from olist_pipeline.pandas_engine.summary import build_summaries
    from olist_pipeline.pandas_engine.transform import transform_all
    from olist_pipeline.spark_engine.extract import extract_csv_files as spark_extract, from_pandas
    from olist_pipeline.spark_engine.summary import build_summaries as spark_summaries
    from olist_pipeline.spark_engine.transform import transform_all as spark_transform

    days = pd.date_range("2016-08-26", "2018-10-17", freq="B").strftime("%Y-%m-%d")
    rates = pd.DataFrame({"rate_date": days, "base_currency": "BRL", "quote_currency": "USD", "rate": "0.3"},
                         dtype="str")
    raw = extract_csv_files() | {"exchange_rates": rates}
    clean = transform_all(raw)
    expected = clean | build_summaries(clean)

    spark_raw = spark_extract(spark) | {"exchange_rates": from_pandas(spark, rates)}
    spark_clean = spark_transform(spark, spark_raw)
    actual = spark_clean | spark_summaries(spark_clean)

    keys = CLEAN_PRIMARY_KEYS | MART_PRIMARY_KEYS
    problems = {t: failures(compare_frames(expected[t], actual[t].toPandas(), keys[t])) for t in keys}
    assert {t: p for t, p in problems.items() if p} == {}
