import pytest

from sample_data import build_raw_sample
from olist_pipeline.pandas_engine.summary import build_summaries
from olist_pipeline.pandas_engine.transform import transform_all


@pytest.fixture
def raw_sample():
    """Dataset mini baru per test, jadi boleh diubah di dalam test."""
    return build_raw_sample()


@pytest.fixture(scope="session")
def clean_sample():
    """Dipakai bersama antar test. Copy dulu sebelum diubah."""
    return transform_all(build_raw_sample())


@pytest.fixture(scope="session")
def mart_sample(clean_sample):
    return build_summaries(clean_sample)
