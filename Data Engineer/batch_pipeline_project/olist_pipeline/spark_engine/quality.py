"""Data quality check versi Spark. Nama dan urutan check sama dengan pandas_engine/quality.py,
jadi log kedua engine bisa dibandingkan baris per baris.

Di Spark setiap action adalah satu job (~0,6 detik overhead). Karena itu setiap tabel ditambah
kolom bantu sekali (penanda FK, lag kalender, dll.), lalu semua check untuk tabel itu dihitung
dalam satu agregasi: 10 job untuk 121 check, bukan ~40 job.
"""

import sys
from collections.abc import Callable
from functools import reduce
from operator import or_

from pyspark.sql import Column, DataFrame, Window
from pyspark.sql import functions as F

from olist_pipeline.config import (
    BRAZIL_BOUNDS,
    BRAZIL_STATES,
    CLEAN_PRIMARY_KEYS,
    MART_PRIMARY_KEYS,
    MAX_SHIPPING_LIMIT_DAYS,
    NON_REVENUE_STATUSES,
    ORDER_STATUSES,
    PAYMENT_TYPES,
)
from olist_pipeline.pandas_engine.quality import FOREIGN_KEYS, ID_COLUMNS, REQUIRED_COLUMNS, _report

# whitespace versi Python (str.isspace), supaya sama dengan str.strip() dan \s di pandas
_WS = "[" + "".join(f"\\x{{{c:x}}}" for c in range(sys.maxunicode + 1) if chr(c).isspace()) + "]"
col = F.col


def _true(condition: Column) -> Column:
    return F.coalesce(condition, F.lit(False))


def _any_null(columns: list[str]) -> Column:
    return reduce(or_, [col(c).isNull() for c in columns])


def _messy_text(text: Column) -> Column:
    return text.isNotNull() & (_true(text.rlike(f"^{_WS}|{_WS}$")) | _true(text.rlike(f"{_WS}{{2,}}|[\\r\\n\\t]"))
                               | (text == ""))


def _with_marker(df: DataFrame, column: str, parent: DataFrame, parent_column: str, marker: str) -> DataFrame:
    """Kolom penanda "nilai ada di induk". Induk di-distinct dulu agar join tidak menggandakan baris."""
    keys = parent.select(col(parent_column).alias(column)).distinct().withColumn(marker, F.lit(True))
    return df.join(keys, column, "left")


class _Checks:
    """Check dicatat berurutan (untuk laporan), tapi dieksekusi berkelompok: satu agregasi per frame."""

    def __init__(self) -> None:
        self._frames: dict[str, DataFrame] = {}
        self._exprs: dict[str, list[Column]] = {}
        self._entries: list[tuple[str, str, tuple[str, str] | Callable[[], int]]] = []
        self.values: dict[str, dict[str, int | float]] = {}

    def frame(self, name: str, df: DataFrame) -> None:
        self._frames[name] = df
        self._exprs[name] = []

    def _add(self, frame: str, expr: Column, alias: str | None = None) -> tuple[str, str]:
        alias = alias or f"_c{len(self._exprs[frame])}"
        self._exprs[frame].append(expr.alias(alias))
        return frame, alias

    def row(self, table: str, rule: str, violation: Column, frame: str | None = None) -> None:
        """True = melanggar. NULL dianggap lolos, sama seperti CHECK di SQL."""
        self._entries.append((table, rule, self._add(frame or table, F.sum(_true(violation).cast("long")))))

    def unique(self, table: str, key: list[str]) -> None:
        # count - countDistinct(struct): struct menyamakan NULL dengan NULL, sama seperti pandas duplicated()
        expr = F.count(F.lit(1)) - F.countDistinct(F.struct(*key))
        self._entries.append((table, f"PK {key} unik", self._add(table, expr)))

    def aux(self, frame: str, name: str, expr: Column) -> None:
        """Nilai bantu (jumlah, total) yang dihitung di agregasi yang sama, dibaca lewat self.values.

        SUM di Spark atas tabel kosong = NULL (pandas: 0). Tanpa coalesce, tabel mart yang kosong membuat
        rekonsiliasi crash (float(None)) alih-alih melaporkan "total order tidak cocok".
        """
        self._add(frame, F.coalesce(expr, F.lit(0)), name)

    def value(self, table: str, rule: str, compute: Callable[[], int]) -> None:
        """Check yang dihitung di driver dari self.values, SETELAH semua agregasi selesai."""
        self._entries.append((table, rule, compute))

    def run(self) -> list[tuple[str, str, int]]:
        for name, df in self._frames.items():   # satu job Spark per frame
            self.values[name] = df.agg(*self._exprs[name]).first().asDict()
        return [(table, rule, int(self.values[source[0]][source[1]] or 0) if isinstance(source, tuple)
                 else int(source())) for table, rule, source in self._entries]


def validate_clean(clean: dict[str, DataFrame]) -> None:
    checks, c = _Checks(), clean

    frames = dict(c)
    for child, column, parent, parent_column in FOREIGN_KEYS:
        frames[child] = _with_marker(frames[child], column, c[parent], parent_column, f"_fk_{column}")
    order_times = c["orders"].dropDuplicates(["order_id"]).select(
        "order_id", col("purchase_at").alias("_purchase_at"), col("purchase_date").alias("_purchase_date"))
    frames["order_items"] = frames["order_items"].join(order_times, "order_id", "left")
    frames["order_reviews"] = frames["order_reviews"].join(order_times, "order_id", "left")
    frames["orders"] = _with_marker(frames["orders"], "purchase_date", c["exchange_rates"], "rate_date", "_has_rate")
    frames["orders"] = _with_marker(frames["orders"], "order_id", c["order_items"], "order_id", "_has_item")
    translation = c["category_translation"].dropDuplicates(["category_name"]).select(
        "category_name", col("category_name_english").alias("_expected_english"))
    frames["products"] = frames["products"].join(translation, "category_name", "left")
    frames["exchange_rates"] = frames["exchange_rates"].withColumn(
        "_gap", F.datediff("rate_date", F.lag("rate_date").over(Window.orderBy("rate_date"))))
    for table, df in frames.items():
        checks.frame(table, df)

    for table, key in CLEAN_PRIMARY_KEYS.items():
        checks.unique(table, key)
        checks.row(table, f"PK {key} tidak NULL", _any_null(key))
    for table, columns in REQUIRED_COLUMNS.items():
        for column in columns:
            checks.row(table, f"{column} tidak NULL", col(column).isNull())
    for table, columns in ID_COLUMNS.items():
        for column in columns:
            checks.row(table, f"{column} = 32 karakter hex", ~_true(col(column).rlike("^[0-9a-f]{32}$")))
    for child, column, parent, parent_column in FOREIGN_KEYS:
        checks.row(child, f"FK {column} -> {parent}.{parent_column}", col(f"_fk_{column}").isNull())

    for table in ["geolocation", "customers", "sellers"]:
        city, state = col("city"), col("state")
        checks.row(table, "zip_code_prefix 5 digit", ~_true(col("zip_code_prefix").rlike(r"^\d{5}$")))
        checks.row(table, "state kode UF valid", state.isNotNull() & ~state.isin(*BRAZIL_STATES))
        checks.row(table, "city hanya huruf kecil tanpa aksen", city.isNotNull() & ~city.rlike(r"^[a-z0-9' \-.]+$"))
        checks.row(table, "city tanpa spasi berlebih", _messy_text(city))
        checks.row(table, "city bukan angka / kode UF", _true(city.rlike(r"^\d+$")) | _true(F.length(city) <= 2))
    b = BRAZIL_BOUNDS
    checks.row("geolocation", "koordinat di dalam Brasil", ~_true(
        col("lat").between(b["lat_min"], b["lat_max"]) & col("lng").between(b["lng_min"], b["lng_max"])))

    checks.row("products", "category_name_english = tabel terjemahan",
               ~_true(col("category_name_english") == col("_expected_english")))
    for column in ["weight_g", "length_cm", "height_cm", "width_cm"]:
        checks.row("products", f"{column} > 0", col(column) <= 0)
    for column in ["name_length", "description_length", "photos_qty"]:
        checks.row("products", f"{column} >= 0", col(column) < 0)
    checks.row("products", "volume_cm3 = length x height x width",
               col("volume_cm3") != col("length_cm") * col("height_cm") * col("width_cm"))

    checks.row("exchange_rates", "brl_to_usd > 0", col("brl_to_usd") <= 0)
    checks.row("exchange_rates", "tanggal kalender tanpa lubang", F.coalesce(col("_gap"), F.lit(1)) != 1)
    checks.row("exchange_rates", "setiap purchase_date order punya kurs", col("_has_rate").isNull(), frame="orders")

    checks.row("orders", "order_status dikenal", ~_true(col("order_status").isin(*ORDER_STATUSES)))
    checks.row("orders", "approved_at >= purchase_at", col("approved_at") < col("purchase_at"))
    checks.row("orders", "delivered_customer_at >= purchase_at", col("delivered_customer_at") < col("purchase_at"))
    checks.row("orders", "delivered_carrier_at >= purchase_at", col("delivered_carrier_at") < col("purchase_at"))
    checks.row("orders", "delivered_carrier_at >= approved_at", col("delivered_carrier_at") < col("approved_at"))
    checks.row("orders", "delivered_carrier_at <= delivered_customer_at",
               col("delivered_carrier_at") > col("delivered_customer_at"))
    checks.row("orders", "estimated_delivery_date >= purchase_date",
               col("estimated_delivery_date") < col("purchase_date"))
    checks.row("orders", "purchase_date = tanggal dari purchase_at",
               ~_true(col("purchase_date") == F.to_date("purchase_at")))
    checks.row("orders", "delivery_days >= 0", col("delivery_days") < 0)
    checks.row("orders", "is_late = (delivery_delay_days > 0)", col("is_late") != (col("delivery_delay_days") > 0))
    checks.row("orders", "is_late NULL kalau belum diterima",
               col("is_late").isNull() != col("delivered_customer_at").isNull())
    checks.row("orders", "order penjualan punya minimal 1 item",
               ~col("order_status").isin(*NON_REVENUE_STATUSES) & col("_has_item").isNull())

    checks.row("order_items", "order_item_id >= 1", col("order_item_id") < 1)
    checks.row("order_items", "price > 0", col("price") <= 0)
    checks.row("order_items", "freight_value >= 0", col("freight_value") < 0)
    checks.row("order_items", "total_item_value = price + freight_value",
               F.abs(col("total_item_value") - (col("price") + col("freight_value"))) > 0.005)
    limit, purchase = col("shipping_limit_at"), col("_purchase_at")
    checks.row("order_items", f"shipping_limit_at dalam [purchase, +{MAX_SHIPPING_LIMIT_DAYS} hari]",
               _true(limit < purchase) | _true(limit > purchase + F.expr(f"INTERVAL {MAX_SHIPPING_LIMIT_DAYS} DAYS")))

    checks.row("order_payments", "payment_sequential >= 1", col("payment_sequential") < 1)
    checks.row("order_payments", "payment_installments >= 1", col("payment_installments") < 1)
    checks.row("order_payments", "payment_value > 0", col("payment_value") <= 0)
    checks.row("order_payments", "payment_type dikenal", ~_true(col("payment_type").isin(*PAYMENT_TYPES)))

    checks.row("order_reviews", "review_score 1-5", ~col("review_score").between(1, 5))
    checks.row("order_reviews", "creation_date >= purchase_date order", col("creation_date") < col("_purchase_date"))
    checks.row("order_reviews", "answer_at >= creation_date", col("answer_at") < col("creation_date"))
    checks.row("order_reviews", "response_hours >= 0", col("response_hours") < 0)
    for column in ["comment_title", "comment_message"]:
        checks.row("order_reviews", f"{column} rapi (tanpa spasi berlebih/kosong)", _messy_text(col(column)))
    checks.row("order_reviews", "has_comment = ada title/message",
               col("has_comment") != (col("comment_title").isNotNull() | col("comment_message").isNotNull()))

    _report(checks.run())


def validate_summaries(mart: dict[str, DataFrame], clean: dict[str, DataFrame]) -> None:
    checks, m = _Checks(), mart
    for table, df in m.items():
        checks.frame(table, df)

    # pembanding dihitung ulang dari clean, tidak memakai summary.py
    sales = clean["orders"].filter(~col("order_status").isin(*NON_REVENUE_STATUSES))
    sale_items = (clean["order_items"].join(sales.select("order_id", "purchase_date", "customer_id"), "order_id")
                  .join(clean["products"].select("product_id", "category_name_english"), "product_id", "left")
                  .join(clean["customers"].select("customer_id", col("state").alias("customer_state")),
                        "customer_id", "left")
                  .withColumns({"sales_date": col("purchase_date"), "sales_month": F.trunc("purchase_date", "month")})
                  .localCheckpoint())
    for table, key in MART_PRIMARY_KEYS.items():
        expected = sale_items.groupBy(*key).agg(F.sum("total_item_value").alias("_clean"))
        checks.frame(f"{table}:revenue", m[table].select(*key, "total_revenue_brl").join(expected, key, "full_outer"))
    checks.frame("clean", sale_items)
    checks.frame("sales", sales)

    for table, key in MART_PRIMARY_KEYS.items():
        checks.unique(table, key)
        checks.row(table, f"PK {key} tidak NULL", _any_null(key))

    for table, df in m.items():
        for column in df.columns:
            if column.startswith("total_") or column.endswith("_brl") or column.endswith("_usd"):
                checks.row(table, f"{column} >= 0", col(column) < 0)
            if column == "total_orders":
                checks.row(table, "total_orders >= 1", col(column) < 1)
            if column == "late_delivery_rate":
                checks.row(table, "late_delivery_rate 0-1", ~col(column).between(0, 1) & col(column).isNotNull())
            if column == "avg_review_score":
                checks.row(table, "avg_review_score 1-5", ~col(column).between(1, 5) & col(column).isNotNull())
            if column == "avg_delivery_days":
                checks.row(table, "avg_delivery_days >= 0", col(column) < 0)
    checks.row("daily_sales", "total = item + freight",
               F.abs(col("total_revenue_brl") - col("item_revenue_brl") - col("freight_revenue_brl")) > 0.011)
    checks.row("daily_sales", "avg_order_value = total / orders",
               F.abs(col("avg_order_value_brl") - col("total_revenue_brl") / col("total_orders")) > 0.006)
    checks.row("daily_sales", "total_items >= total_orders", col("total_items") < col("total_orders"))
    checks.row("seller_performance", "seller_state tidak NULL", col("seller_state").isNull())

    for table in MART_PRIMARY_KEYS:
        checks.row(table, "revenue per baris = clean (selisih <= 0,006)",
                   col("total_revenue_brl").isNull() | col("_clean").isNull()
                   | (F.abs(col("total_revenue_brl") - col("_clean")) > 0.006), frame=f"{table}:revenue")
    for table, df in m.items():
        checks.aux(table, "_rows", F.count(F.lit(1)))
        for column in ["total_orders", "total_items", "total_revenue_brl", "total_revenue_usd"]:
            if column in df.columns:
                checks.aux(table, f"_sum_{column}", F.sum(column))
    checks.aux("clean", "_items", F.count(F.lit(1)))
    checks.aux("clean", "_revenue", F.sum("total_item_value"))
    checks.aux("clean", "_sellers", F.countDistinct("seller_id"))
    checks.aux("sales", "_orders", F.count(F.lit(1)))

    def reconcile(table: str, rule: str, actual: Callable[[], float], expected: Callable[[], float],
                  tolerance: Callable[[], float]) -> None:
        # nilainya baru ada setelah agregasi jalan, jadi label dibuat di sini
        def compute() -> int:
            a, e = float(actual()), float(expected())
            reconcile.labels[(table, rule)] = f"{rule} ({a:,.2f} vs {e:,.2f})"
            return int(abs(a - e) > tolerance())
        checks.value(table, rule, compute)
    reconcile.labels = {}

    v = checks.values
    for table in ["daily_sales", "state_delivery_summary"]:
        reconcile(table, "total order = order penjualan clean", lambda t=table: v[t]["_sum_total_orders"],
                  lambda: v["sales"]["_orders"], lambda: 0)
    reconcile("monthly_category_sales", "total item = item penjualan clean",
              lambda: v["monthly_category_sales"]["_sum_total_items"], lambda: v["clean"]["_items"], lambda: 0)
    reconcile("monthly_category_sales", "total revenue USD = daily_sales",
              lambda: v["monthly_category_sales"]["_sum_total_revenue_usd"],
              lambda: v["daily_sales"]["_sum_total_revenue_usd"],
              lambda: 0.005 * (v["daily_sales"]["_rows"] + v["monthly_category_sales"]["_rows"]))
    reconcile("seller_performance", "jumlah seller = seller yang punya penjualan",
              lambda: v["seller_performance"]["_rows"], lambda: v["clean"]["_sellers"], lambda: 0)
    reconcile("total", "revenue seluruh mart = clean", lambda: v["daily_sales"]["_sum_total_revenue_brl"],
              lambda: v["clean"]["_revenue"], lambda: 0.005 * v["daily_sales"]["_rows"] + 0.01)

    results = checks.run()
    _report([(t, reconcile.labels.get((t, rule), rule), n) for t, rule, n in results])
