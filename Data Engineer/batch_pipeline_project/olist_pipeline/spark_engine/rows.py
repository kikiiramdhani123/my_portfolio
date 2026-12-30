"""Simpan jumlah baris DataFrame yang sudah diketahui supaya tidak perlu count() lagi.

Di Spark setiap count() adalah satu job (~0,6 detik di laptop pengujian), beda dengan len(df) di pandas.
"""

import weakref

from pyspark.sql import DataFrame

_known: dict[int, tuple[weakref.ref, int]] = {}


def remember(df: DataFrame, rows: int) -> DataFrame:
    _known[id(df)] = (weakref.ref(df), rows)
    return df


def count(df: DataFrame) -> int:
    entry = _known.get(id(df))
    if entry and entry[0]() is df:   # id() bisa dipakai ulang setelah objek lama terhapus
        return entry[1]
    rows = df.count()
    remember(df, rows)
    return rows
