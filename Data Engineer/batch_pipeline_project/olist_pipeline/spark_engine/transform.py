"""Transform versi Spark: raw -> clean. Aturannya sama persis dengan pandas_engine/transform.py.

Hal yang berbeda dari versi pandas:
  1. Spark lazy, jadi jumlah baris per aturan dihitung lewat RuleSet dalam satu job per tabel.
  2. Di Spark NULL > 0 hasilnya NULL (di pandas NaN > 0 = False). Kondisi dibungkus _true()
     supaya perilakunya sama.
  3. Tidak ada urutan baris bawaan, "duplikat pertama" ditentukan dari _row_id hasil extract.
  4. Uang pakai DecimalType, bukan float.
"""

import logging
import sys
import unicodedata
from datetime import date
from functools import reduce
from itertools import chain, count
from operator import or_

import pandas as pd
from pyspark.sql import Column, DataFrame, SparkSession, Window
from pyspark.sql import functions as F

from olist_pipeline.config import (
    BRAZIL_BOUNDS,
    BRAZIL_STATES,
    CATEGORY_TRANSLATION_OVERRIDES,
    CITY_ABBREVIATIONS,
    MAX_SHIPPING_LIMIT_DAYS,
    NON_REVENUE_STATUSES,
    ORDER_STATUSES,
    PAYMENT_TYPES,
    UNKNOWN_CATEGORY,
)
from olist_pipeline.spark_engine import rows
from olist_pipeline.spark_engine.extract import ROW_ID, TS_FORMAT
from olist_pipeline.spark_engine.quality import validate_clean

logger = logging.getLogger(__name__)

MONEY = "decimal(10,2)"
RATE = "decimal(12,6)"


def _log(table: str, action: str, rule: str, count: int) -> None:
    logger.info("%-20s | %-7s | %-62s : %8s", table, action, rule, f"{count:,}")


def _true(condition: Column) -> Column:
    """NULL -> False, meniru perbandingan di pandas."""
    return F.coalesce(condition, F.lit(False))


class RuleSet:
    """Kumpulan aturan transform untuk satu tabel.

    Setiap aturan cuma menambah kolom flag. Semua flag baru dijumlahkan di finish() dalam satu
    agregasi, jadi log jumlah baris per aturan cukup dibayar dengan satu job Spark.

    Catatan: flag sengaja tidak merujuk status "hidup" dari aturan sebelumnya. Versi awalnya
    begitu, dan optimizer Spark meng-inline ekspresinya sampai ukurannya berlipat dua tiap aturan.
    Akibatnya OutOfMemoryError saat menyusun query plan, bahkan untuk 5 baris data.
    Status hidup sekarang dihitung di finish() setelah checkpoint.
    """

    def __init__(self, df: DataFrame, table: str):
        self.table = table
        self.df = df
        # (aksi, aturan, kolom flag, drop sebelumnya). Kalau drop sebelumnya None, kolomnya berisi jumlah.
        self._flags: list[tuple[str, str, str, tuple[str, ...] | None]] = []
        self._drops: list[str] = []
        self.rows = 0

    def drop_full_duplicates(self, columns: list[str]) -> None:
        """Harus jadi aturan pertama. Yang disimpan baris dengan _row_id terkecil.

        Pakai groupBy (hash) bukan window row_number, karena window harus mengurutkan 1 juta
        baris geolocation berdasarkan 5 kolom teks.
        """
        rule = "duplikat penuh (semua kolom sama)"
        if self._flags:
            # exchange_rates dedupe setelah aturan lain, groupBy akan menghilangkan kolom flag-nya
            self.drop(rule, self.alive() & (F.row_number().over(
                Window.partitionBy(*columns).orderBy(self.alive().desc(), F.col(ROW_ID))) > 1))
            return
        self.df = self.df.groupBy(*columns).agg(F.min(ROW_ID).alias(ROW_ID),
                                                (F.count(F.lit(1)) - 1).alias("_duplicates"))
        self._flags.append(("BUANG", rule, "_duplicates", None))

    def alive(self, drops: tuple[str, ...] | list[str] | None = None) -> Column:
        """Baris yang belum dibuang oleh aturan BUANG mana pun."""
        drops = self._drops if drops is None else drops
        return ~reduce(or_, [F.col(d) for d in drops]) if drops else F.lit(True)

    def _flag(self, action: str, rule: str, condition: Column) -> Column:
        name = f"_flag{len(self._flags)}"
        self.df = self.df.withColumn(name, _true(condition))
        self._flags.append((action, rule, name, tuple(self._drops)))
        return F.col(name)

    def drop(self, rule: str, condition: Column) -> None:
        self._flag("BUANG", rule, condition)
        self._drops.append(self._flags[-1][2])

    def set_null(self, rule: str, column: str, condition: Column) -> None:
        flag = self._flag("NULL", rule, condition)
        self.df = self.df.withColumn(column, F.when(flag, F.lit(None)).otherwise(F.col(column)))

    def fix(self, rule: str, column: str, condition: Column, value: Column) -> None:
        flag = self._flag("KOREKSI", rule, condition)
        self.df = self.df.withColumn(column, F.when(flag, value).otherwise(F.col(column)))

    def note(self, action: str, rule: str, condition: Column) -> None:
        """Cuma mencatat jumlah, nilainya diganti terpisah lewat with_columns."""
        self._flag(action, rule, condition)

    def warn_unparsed(self, column: str, parsed: Column, kind: str) -> Column:
        self._flag("WARN", f"{self.table}.{column}: %d nilai {kind} tidak bisa di-parse -> NULL",
                   parsed.isNull() & F.col(column).isNotNull())
        return parsed

    def with_columns(self, **columns: Column) -> None:
        self.df = self.df.withColumns(columns)

    def join(self, other: DataFrame, on: str | list[str]) -> None:
        self.df = self.df.join(other, on=on, how="left")

    def finish(self, columns: list[str]) -> DataFrame:
        """Dua job Spark: materialisasi + putus lineage, lalu hitung semua flag sekaligus.

        Pakai localCheckpoint, bukan cache. Cache tetap membawa seluruh riwayat transformasi,
        dan tabel hilir (reviews -> orders -> items -> ...) akhirnya membawa query plan raksasa
        yang bikin count() 2 baris butuh 10 detik lalu OOM.
        """
        flagged = self.df.localCheckpoint()
        sums = [F.sum(F.col(flag) if before is None else (F.col(flag) & self.alive(before)).cast("long")).alias(flag)
                for _, _, flag, before in self._flags]
        counts = flagged.agg(*sums, F.sum(self.alive().cast("long")).alias("_rows")).first()
        for action, rule, flag, _ in self._flags:
            value = counts[flag] or 0
            if action == "WARN":
                if value:
                    logger.warning(rule, value)
            else:
                _log(self.table, action, rule, value)
        self.rows = counts["_rows"] or 0
        return rows.remember(flagged.filter(self.alive()).select(*columns), self.rows)


def _deduplicate(rules: RuleSet, key: list[str], columns: list[str]) -> None:
    rules.drop_full_duplicates(columns)
    rules.drop(f"duplikat primary key {key}", rules.alive() & (F.row_number().over(
        Window.partitionBy(*key).orderBy(rules.alive().desc(), F.col(ROW_ID))) > 1))


_markers = count()


def _exists_in(rules: RuleSet, other: DataFrame, key: str, other_key: str | None = None) -> Column:
    """Padanan Series.isin, lewat left join ke nilai unik tabel lain."""
    marker = f"_in_{other_key or key}_{next(_markers)}"
    rules.join(other.select(F.col(other_key or key).alias(key)).distinct().withColumn(marker, F.lit(True)), key)
    return F.col(marker).isNotNull()


def _to_number(rules: RuleSet, column: str, spark_type: str) -> Column:
    return rules.warn_unparsed(column, F.col(column).try_cast(spark_type), "angka")


def _to_int(rules: RuleSet, column: str) -> Column:
    # sama seperti pandas: "225.0" dianggap valid, parse ke double dulu baru ke integer
    return _to_number(rules, column, "double").cast("long")


def _to_timestamp(rules: RuleSet, column: str) -> Column:
    return rules.warn_unparsed(column, F.try_to_timestamp(F.col(column), F.lit(TS_FORMAT)), "tanggal")


def _build_accent_map() -> tuple[str, str, dict[str, str]]:
    """Tabel karakter beraksen -> tanpa aksen untuk F.translate.

    Dihitung sekali dari unicodedata supaya hasilnya sama dengan versi pandas, tanpa Python UDF
    (UDF mengirim setiap baris bolak-balik JVM <-> Python, jauh lebih lambat).
    """
    source, target, deleted, multi = [], [], [], {}
    for code in chain(range(0x80, 0x250), range(0x300, 0x370), range(0x1E00, 0x1F00), range(0x2000, 0x2070)):
        char = chr(code)
        stripped = "".join(c for c in unicodedata.normalize("NFKD", char) if not unicodedata.combining(c))
        if stripped == char:
            continue
        if len(stripped) == 1:
            source.append(char)
            target.append(stripped)
        elif not stripped:
            deleted.append(char)
        else:
            multi[char] = stripped
    # F.translate menghapus karakter source yang tidak punya pasangan di target, jadi taruh di akhir
    return "".join(source + deleted), "".join(target), multi


_ACCENT_FROM, _ACCENT_TO, _ACCENT_MULTI = _build_accent_map()
# \s di Python mencakup whitespace Unicode, sedangkan \s di regex Java cuma ASCII
_PY_WHITESPACE = "[" + "".join(f"\\x{{{c:x}}}" for c in range(sys.maxunicode + 1) if chr(c).isspace()) + "]+"


def normalize_city(city: Column) -> Column:
    text = F.translate(F.lower(city), "´`’‘", "''''")
    text = F.translate(text, _ACCENT_FROM, _ACCENT_TO)
    for char, replacement in _ACCENT_MULTI.items():
        text = F.replace(text, F.lit(char), F.lit(replacement))
    text = F.regexp_replace(text, r"\(.*?\)", " ")
    text = F.split(text, r"[/\\,]").getItem(0)
    text = F.regexp_replace(text, r"[^a-z0-9' \-.]", "")
    text = F.trim(F.regexp_replace(text, r"\s+", " "))
    return F.when(text == "", None).otherwise(text)


def _clean_text(text: Column) -> Column:
    cleaned = F.trim(F.regexp_replace(text, _PY_WHITESPACE, " "))
    return F.when(cleaned == "", None).otherwise(cleaned)


def _normalize_zip(zip_code: Column) -> Column:
    trimmed = F.trim(zip_code)
    # F.lpad memotong string yang lebih dari 5 karakter, beda dengan str.zfill di pandas
    return F.when(F.length(trimmed) < 5, F.lpad(trimmed, 5, "0")).otherwise(trimmed)


def transform_geolocation(raw: DataFrame) -> DataFrame:
    table = "geolocation"
    df = raw.withColumnsRenamed({
        "geolocation_zip_code_prefix": "zip_code_prefix", "geolocation_lat": "lat",
        "geolocation_lng": "lng", "geolocation_city": "city", "geolocation_state": "state",
    })
    data_columns = ["zip_code_prefix", "lat", "lng", "city", "state"]
    rules = RuleSet(df, table)
    rules.drop_full_duplicates(data_columns)
    rules.with_columns(zip_code_prefix=_normalize_zip(F.col("zip_code_prefix")),
                       lat=_to_number(rules, "lat", "double"), lng=_to_number(rules, "lng", "double"))
    b = BRAZIL_BOUNDS
    inside = F.col("lat").between(b["lat_min"], b["lat_max"]) & F.col("lng").between(b["lng_min"], b["lng_max"])
    rules.drop("koordinat di luar wilayah Brasil / tidak valid", ~_true(inside))
    rules.drop("zip code bukan 5 digit", ~_true(F.col("zip_code_prefix").rlike(r"^\d{5}$")))
    rules.with_columns(city=normalize_city(F.col("city")), state=F.upper(F.trim(F.col("state"))))
    rules.drop("kode negara bagian tidak dikenal", ~_true(F.col("state").isin(*BRAZIL_STATES)))
    points = rules.finish(data_columns)

    # mode(deterministic=True): kalau seri, ambil nilai terkecil (sama dengan urutan abjad di pandas)
    result = points.groupBy("zip_code_prefix").agg(
        F.median("lat").alias("lat"), F.median("lng").alias("lng"),
        F.mode("city", True).alias("city"), F.mode("state", True).alias("state"),
    ).select(*data_columns).localCheckpoint()
    _log(table, "AGREGASI", f"{rules.rows:,} titik koordinat -> 1 baris per zip code", rows.count(result))
    return result


def _resolve_city(rules: RuleSet, geolocation: DataFrame) -> None:
    rules.join(geolocation.select("zip_code_prefix", F.col("city").alias("_geo_city")), "zip_code_prefix")
    city = normalize_city(F.col("city"))
    for short, full in CITY_ABBREVIATIONS.items():
        city = F.when(city == short, F.lit(full)).otherwise(city)
    rules.with_columns(_city=city)
    raw_city, city = F.col("city"), F.col("_city")
    rules.note("KOREKSI", "nama kota dinormalisasi (aksen, '/uf', spasi, singkatan)",
               F.coalesce(city, F.lit("")) != F.coalesce(raw_city, F.lit("")))
    invalid = (_true(raw_city.contains("@")) | city.isNull()
               | _true(city.rlike(r"^\d+$")) | _true(F.length(city) <= 2))
    rules.note("KOREKSI", "kota invalid -> kota geolocation dari zip", invalid & F.col("_geo_city").isNotNull())
    rules.note("NULL", "kota invalid & zip tidak ada di geolocation", invalid & F.col("_geo_city").isNull())
    rules.with_columns(city=F.when(invalid, F.col("_geo_city")).otherwise(city))


def _transform_party(raw: DataFrame, prefix: str, id_column: str, geolocation: DataFrame,
                     table: str, columns: list[str]) -> DataFrame:
    df = raw.withColumnsRenamed({
        f"{prefix}_zip_code_prefix": "zip_code_prefix", f"{prefix}_city": "city", f"{prefix}_state": "state",
    })
    rules = RuleSet(df, table)
    _deduplicate(rules, [id_column], [c for c in df.columns if c != ROW_ID])
    rules.with_columns(zip_code_prefix=_normalize_zip(F.col("zip_code_prefix")))
    rules.drop("zip code bukan 5 digit", ~_true(F.col("zip_code_prefix").rlike(r"^\d{5}$")))
    _resolve_city(rules, geolocation)
    rules.with_columns(state=F.upper(F.trim(F.col("state"))))
    rules.set_null("kode negara bagian tidak dikenal", "state", ~_true(F.col("state").isin(*BRAZIL_STATES)))
    return rules.finish(columns)


def transform_customers(raw: DataFrame, geolocation: DataFrame) -> DataFrame:
    return _transform_party(raw, "customer", "customer_id", geolocation, "customers",
                            ["customer_id", "customer_unique_id", "zip_code_prefix", "city", "state"])


def transform_sellers(raw: DataFrame, geolocation: DataFrame) -> DataFrame:
    return _transform_party(raw, "seller", "seller_id", geolocation, "sellers",
                            ["seller_id", "zip_code_prefix", "city", "state"])


def _clean_category(category: Column) -> Column:
    return F.coalesce(F.trim(category), F.lit(UNKNOWN_CATEGORY))


def transform_category_translation(spark: SparkSession, raw: DataFrame, products_raw: DataFrame) -> DataFrame:
    table = "category_translation"
    df = raw.select(F.trim("product_category_name").alias("category_name"),
                    F.trim("product_category_name_english").alias("category_name_english"), ROW_ID)
    rules = RuleSet(df, table)
    _deduplicate(rules, ["category_name"], ["category_name", "category_name_english"])
    result = rules.finish(["category_name", "category_name_english"])

    # tabelnya kecil (~70 baris), aman di-collect ke driver
    known = {row[0] for row in result.select("category_name").collect()}
    overrides = {k: v for k, v in CATEGORY_TRANSLATION_OVERRIDES.items() if k not in known}
    _log(table, "TAMBAH", "terjemahan manual (config.CATEGORY_TRANSLATION_OVERRIDES)", len(overrides))
    used = {row[0] for row in products_raw.select(_clean_category(F.col("product_category_name"))).distinct().collect()}
    missing = sorted(used - known - set(overrides))
    _log(table, "TAMBAH", "kategori tanpa terjemahan -> pakai nama asli", len(missing))
    # Dikirim lewat pandas + Arrow. spark.createDataFrame(list) butuh worker Python, dan di Windows
    # itu berarti satu python.exe baru per partisi (+~55 detik untuk 3 baris).
    extra = spark.createDataFrame(
        pd.DataFrame(list(overrides.items()) + [(name, name) for name in missing],
                     columns=["category_name", "category_name_english"], dtype="str"),
        "category_name string, category_name_english string")
    combined = result.unionByName(extra).localCheckpoint()
    return rows.remember(combined, rules.rows + len(overrides) + len(missing))


def transform_products(raw: DataFrame, translation: DataFrame) -> DataFrame:
    table = "products"
    df = raw.withColumnsRenamed({
        "product_category_name": "category_name",
        "product_name_lenght": "name_length",
        "product_description_lenght": "description_length",
        "product_photos_qty": "photos_qty",
        "product_weight_g": "weight_g",
        "product_length_cm": "length_cm",
        "product_height_cm": "height_cm",
        "product_width_cm": "width_cm",
    })
    rules = RuleSet(df, table)
    _deduplicate(rules, ["product_id"], [c for c in df.columns if c != ROW_ID])
    rules.note("KOREKSI", f"kategori kosong -> '{UNKNOWN_CATEGORY}'", F.col("category_name").isNull())
    rules.with_columns(category_name=_clean_category(F.col("category_name")))
    for column in ["name_length", "description_length", "photos_qty"]:
        rules.with_columns(**{column: _to_int(rules, column)})
        rules.set_null(f"{column} negatif", column, F.col(column) < 0)
    for column in ["weight_g", "length_cm", "height_cm", "width_cm"]:
        rules.with_columns(**{column: _to_int(rules, column)})
        rules.set_null(f"{column} <= 0 (mustahil secara fisik)", column, F.col(column) <= 0)
    rules.with_columns(volume_cm3=F.col("length_cm") * F.col("height_cm") * F.col("width_cm"))
    rules.join(translation, "category_name")
    return rules.finish(["product_id", "category_name", "category_name_english", "name_length",
                         "description_length", "photos_qty", "weight_g", "length_cm", "height_cm",
                         "width_cm", "volume_cm3"])


def transform_exchange_rates(spark: SparkSession, raw: DataFrame, until: date) -> DataFrame:
    table = "exchange_rates"
    rules = RuleSet(raw, table)
    rules.with_columns(rate_date=F.try_to_date(F.col("rate_date"), "yyyy-MM-dd"),
                       brl_to_usd=_to_number(rules, "rate", RATE))
    rules.drop("tanggal kurs tidak valid", F.col("rate_date").isNull())
    rules.drop("kurs <= 0 / tidak valid", ~_true(F.col("brl_to_usd") > 0))
    _deduplicate(rules, ["rate_date"], ["rate_date", "brl_to_usd"])
    rates = rules.finish(["rate_date", "brl_to_usd"])

    first, last = rates.agg(F.min("rate_date"), F.max("rate_date")).first()
    last = max(until, last)
    days = (last - first).days + 1
    calendar = spark.range(1).select(F.explode(F.sequence(
        F.lit(first), F.lit(last), F.expr("INTERVAL 1 DAY"))).alias("rate_date"))
    # cuma ~783 baris, window tanpa partisi tidak masalah
    previous = Window.orderBy("rate_date").rowsBetween(Window.unboundedPreceding, Window.currentRow)
    result = (calendar.join(rates, "rate_date", "left")
              .withColumn("is_filled", F.col("brl_to_usd").isNull())
              .withColumn("brl_to_usd", F.last("brl_to_usd", ignorenulls=True).over(previous))
              .select("rate_date", "brl_to_usd", "is_filled").localCheckpoint())
    _log(table, "ISI", "tanggal tanpa kurs (akhir pekan/libur) -> forward fill", days - rules.rows)
    return rows.remember(result, days)


ORDER_COLUMNS = ["order_id", "customer_id", "order_status", "purchase_at", "approved_at", "delivered_carrier_at",
                 "delivered_customer_at", "estimated_delivery_date", "purchase_date", "delivery_days",
                 "delivery_delay_days", "is_late"]


def transform_orders(raw: DataFrame, customers: DataFrame) -> DataFrame:
    table = "orders"
    df = raw.withColumnsRenamed({
        "order_purchase_timestamp": "purchase_at",
        "order_approved_at": "approved_at",
        "order_delivered_carrier_date": "delivered_carrier_at",
        "order_delivered_customer_date": "delivered_customer_at",
        "order_estimated_delivery_date": "estimated_delivery_date",
    })
    rules = RuleSet(df, table)
    _deduplicate(rules, ["order_id"], [c for c in df.columns if c != ROW_ID])
    rules.with_columns(order_status=F.lower(F.trim(F.col("order_status"))))
    rules.drop("status order tidak dikenal", ~_true(F.col("order_status").isin(*ORDER_STATUSES)))

    for column in ["purchase_at", "approved_at", "delivered_carrier_at", "delivered_customer_at",
                   "estimated_delivery_date"]:
        rules.with_columns(**{column: _to_timestamp(rules, column)})
    rules.with_columns(estimated_delivery_date=F.to_date("estimated_delivery_date"))
    rules.drop("tanggal beli / estimasi kosong",
               F.col("purchase_at").isNull() | F.col("estimated_delivery_date").isNull())

    has_customer = _exists_in(rules, customers, "customer_id")
    rules.drop("customer tidak dikenal", ~has_customer)
    purchase, carrier = F.col("purchase_at"), F.col("delivered_carrier_at")
    rules.drop("approved sebelum purchase", F.col("approved_at") < purchase)
    rules.drop("diterima customer sebelum purchase", F.col("delivered_customer_at") < purchase)
    rules.set_null("carrier sebelum purchase", "delivered_carrier_at", carrier < purchase)
    rules.set_null("carrier sebelum approved", "delivered_carrier_at", carrier < F.col("approved_at"))
    rules.set_null("carrier setelah diterima customer", "delivered_carrier_at",
                   carrier > F.col("delivered_customer_at"))

    delivered_date = F.to_date("delivered_customer_at")
    rules.with_columns(purchase_date=F.to_date("purchase_at"))
    rules.with_columns(delivery_days=F.datediff(delivered_date, F.col("purchase_date")),
                       delivery_delay_days=F.datediff(delivered_date, F.col("estimated_delivery_date")))
    rules.with_columns(is_late=F.col("delivery_delay_days") > 0)
    return rules.finish(ORDER_COLUMNS)


def drop_orders_without_items(orders: DataFrame, items: DataFrame) -> DataFrame:
    rules = RuleSet(orders, "orders")
    has_item = _exists_in(rules, items, "order_id")
    rules.drop("tanpa item & status bukan canceled/unavailable",
               ~has_item & ~F.col("order_status").isin(*NON_REVENUE_STATUSES))
    return rules.finish(ORDER_COLUMNS)


def transform_order_items(raw: DataFrame, orders: DataFrame, products: DataFrame,
                          sellers: DataFrame) -> DataFrame:
    table = "order_items"
    df = raw.withColumnRenamed("shipping_limit_date", "shipping_limit_at")
    rules = RuleSet(df, table)
    _deduplicate(rules, ["order_id", "order_item_id"], [c for c in df.columns if c != ROW_ID])
    rules.join(orders.select("order_id", F.col("purchase_at").alias("_purchase_at")), "order_id")
    rules.drop("order induk tidak ada / dibuang", F.col("_purchase_at").isNull())
    rules.drop("produk tidak dikenal", ~_exists_in(rules, products, "product_id"))
    rules.drop("seller tidak dikenal", ~_exists_in(rules, sellers, "seller_id"))

    rules.with_columns(order_item_id=_to_int(rules, "order_item_id"),
                       price=_to_number(rules, "price", MONEY),
                       freight_value=_to_number(rules, "freight_value", MONEY),
                       shipping_limit_at=_to_timestamp(rules, "shipping_limit_at"))
    rules.drop("order_item_id < 1 / tidak valid", ~_true(F.col("order_item_id") >= 1))
    rules.drop("price <= 0 / tidak valid", ~_true(F.col("price") > 0))
    rules.drop("freight_value < 0 / tidak valid", ~_true(F.col("freight_value") >= 0))

    limit, purchase = F.col("shipping_limit_at"), F.col("_purchase_at")
    out_of_range = _true(limit < purchase) | _true(
        limit > purchase + F.expr(f"INTERVAL {int(MAX_SHIPPING_LIMIT_DAYS)} DAYS"))
    rules.set_null(f"batas kirim sebelum purchase / > {MAX_SHIPPING_LIMIT_DAYS} hari setelahnya",
                   "shipping_limit_at", out_of_range)
    rules.with_columns(total_item_value=F.col("price") + F.col("freight_value"))
    return rules.finish(["order_id", "order_item_id", "product_id", "seller_id", "shipping_limit_at", "price",
                         "freight_value", "total_item_value"])


def transform_order_payments(raw: DataFrame, orders: DataFrame) -> DataFrame:
    table = "order_payments"
    rules = RuleSet(raw, table)
    _deduplicate(rules, ["order_id", "payment_sequential"], [c for c in raw.columns if c != ROW_ID])
    rules.drop("order induk tidak ada / dibuang", ~_exists_in(rules, orders, "order_id"))
    rules.with_columns(payment_type=F.lower(F.trim(F.col("payment_type"))),
                       payment_sequential=_to_int(rules, "payment_sequential"),
                       payment_installments=_to_int(rules, "payment_installments"),
                       payment_value=_to_number(rules, "payment_value", MONEY))
    rules.drop("payment_sequential < 1 / tidak valid", ~_true(F.col("payment_sequential") >= 1))
    rules.drop("payment_value <= 0 / tidak valid", ~_true(F.col("payment_value") > 0))
    rules.drop("payment_type tidak dikenal (not_defined)", ~_true(F.col("payment_type").isin(*PAYMENT_TYPES)))
    rules.fix("payment_installments 0 -> 1", "payment_installments",
              F.col("payment_installments") == 0, F.lit(1).cast("long"))
    rules.drop("payment_installments tidak valid", ~_true(F.col("payment_installments") >= 1))
    return rules.finish(["order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value"])


def transform_order_reviews(raw: DataFrame, orders: DataFrame) -> DataFrame:
    table = "order_reviews"
    df = raw.withColumnsRenamed({
        "review_comment_title": "comment_title",
        "review_comment_message": "comment_message",
        "review_creation_date": "creation_date",
        "review_answer_timestamp": "answer_at",
    })
    rules = RuleSet(df, table)
    _deduplicate(rules, ["review_id", "order_id"], [c for c in df.columns if c != ROW_ID])
    rules.join(orders.select("order_id", F.col("purchase_date").alias("_purchase_date")), "order_id")
    rules.drop("order induk tidak ada / dibuang", F.col("_purchase_date").isNull())

    rules.with_columns(review_score=_to_int(rules, "review_score"),
                       creation_date=F.to_date(_to_timestamp(rules, "creation_date")),
                       answer_at=_to_timestamp(rules, "answer_at"))
    rules.drop("review_score di luar 1-5", ~_true(F.col("review_score").between(1, 5)))
    rules.drop("tanggal review kosong", F.col("creation_date").isNull())
    rules.drop("review dibuat sebelum order dibeli", F.col("creation_date") < F.col("_purchase_date"))
    rules.set_null("dijawab sebelum review dibuat", "answer_at",
                   F.col("answer_at") < F.col("creation_date").cast("timestamp_ntz"))

    for column in ["comment_title", "comment_message"]:
        cleaned = _clean_text(F.col(column))
        rules.note("KOREKSI", f"{column}: spasi/baris baru dirapikan", cleaned.isNotNull() & (cleaned != F.col(column)))
        rules.note("NULL", f"{column}: hanya berisi spasi", cleaned.isNull() & F.col(column).isNotNull())
        rules.with_columns(**{column: cleaned})

    rules.with_columns(
        has_comment=F.col("comment_title").isNotNull() | F.col("comment_message").isNotNull(),
        response_hours=F.round(F.timestamp_diff("SECOND", F.col("creation_date").cast("timestamp_ntz"),
                                                F.col("answer_at")) / 3600, 2),
    )
    return rules.finish(["review_id", "order_id", "review_score", "comment_title", "comment_message",
                         "creation_date", "answer_at", "has_comment", "response_hours"])


def transform_all(spark: SparkSession, raw: dict[str, DataFrame]) -> dict[str, DataFrame]:
    geolocation = transform_geolocation(raw["geolocation"])
    customers = transform_customers(raw["customers"], geolocation)
    sellers = transform_sellers(raw["sellers"], geolocation)
    translation = transform_category_translation(spark, raw["category_translation"], raw["products"])
    products = transform_products(raw["products"], translation)

    orders = transform_orders(raw["orders"], customers)
    items = transform_order_items(raw["order_items"], orders, products, sellers)
    orders = drop_orders_without_items(orders, items)
    payments = transform_order_payments(raw["order_payments"], orders)
    reviews = transform_order_reviews(raw["order_reviews"], orders)

    until = orders.agg(F.max("purchase_date")).first()[0]
    exchange_rates = transform_exchange_rates(spark, raw["exchange_rates"], until)

    clean = {
        "category_translation": translation, "geolocation": geolocation, "customers": customers,
        "sellers": sellers, "products": products, "exchange_rates": exchange_rates, "orders": orders,
        "order_items": items, "order_payments": payments, "order_reviews": reviews,
    }
    for name, df in clean.items():
        logger.info("%-20s : raw %9s -> clean %9s baris", name, f"{rows.count(raw[name]):,}", f"{rows.count(df):,}")
    validate_clean(clean)
    return clean
