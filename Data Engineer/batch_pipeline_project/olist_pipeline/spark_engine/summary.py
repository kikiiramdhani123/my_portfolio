"""Summary versi Spark: clean -> mart. Definisi metriknya sama dengan pandas_engine/summary.py."""

import logging

from pyspark.sql import Column, DataFrame, Window
from pyspark.sql import functions as F

from olist_pipeline.config import NON_REVENUE_STATUSES
from olist_pipeline.spark_engine.quality import validate_summaries

logger = logging.getLogger(__name__)


def sales_orders(orders: DataFrame) -> DataFrame:
    return orders.filter(~F.col("order_status").isin(*NON_REVENUE_STATUSES))


def latest_review_score(reviews: DataFrame) -> DataFrame:
    latest = Window.partitionBy("order_id").orderBy(
        F.col("answer_at").desc_nulls_last(), F.col("creation_date").desc_nulls_last(), F.col("review_id").desc())
    return (reviews.withColumn("_rank", F.row_number().over(latest))
            .filter("_rank = 1").select("order_id", "review_score"))


def _sales_items(clean: dict[str, DataFrame], orders: DataFrame) -> DataFrame:
    items = (clean["order_items"].join(orders.select("order_id", "purchase_date"), "order_id")
             .join(clean["products"].select("product_id", "category_name_english"), "product_id", "left")
             .join(clean["exchange_rates"].select(F.col("rate_date").alias("purchase_date"), "brl_to_usd"),
                   "purchase_date", "left")
             .cache())
    missing = items.filter(F.col("brl_to_usd").isNull()).count()
    if missing:
        raise ValueError(f"{missing} item tidak punya kurs pada tanggal belinya")
    return items.withColumns({
        "total_item_value_usd": F.col("total_item_value") * F.col("brl_to_usd"),
        "sales_month": F.trunc("purchase_date", "month"),
    })


def _order_facts(clean: dict[str, DataFrame], orders: DataFrame, items: DataFrame) -> DataFrame:
    delivered = (F.col("order_status") == "delivered") & F.col("delivered_customer_at").isNotNull()
    revenue = items.groupBy("order_id").agg(F.sum("total_item_value").alias("revenue_brl"))
    return (orders.join(revenue, "order_id", "left")
            .join(latest_review_score(clean["order_reviews"]), "order_id", "left")
            .select("order_id", "customer_id", "revenue_brl", "review_score",
                    F.when(delivered, F.col("delivery_days")).alias("delivered_days"),
                    F.when(delivered, F.col("is_late").cast("int")).alias("delivered_late"))
            .cache())


def _delivery_and_review_metrics() -> list[Column]:
    return [
        F.round(F.avg("review_score"), 2).alias("avg_review_score"),
        F.round(F.avg("delivered_days"), 2).alias("avg_delivery_days"),
        F.round(F.avg("delivered_late"), 4).alias("late_delivery_rate"),
    ]


def build_daily_sales(items: DataFrame) -> DataFrame:
    daily = items.groupBy(F.col("purchase_date").alias("sales_date")).agg(
        F.countDistinct("order_id").alias("total_orders"),
        F.count(F.lit(1)).alias("total_items"),
        F.round(F.sum("price"), 2).alias("item_revenue_brl"),
        F.round(F.sum("freight_value"), 2).alias("freight_revenue_brl"),
        F.round(F.sum("total_item_value"), 2).alias("total_revenue_brl"),
        F.round(F.sum("total_item_value_usd"), 2).alias("total_revenue_usd"),
    )
    return daily.withColumn("avg_order_value_brl", F.round(F.col("total_revenue_brl") / F.col("total_orders"), 2))


def build_monthly_category_sales(items: DataFrame) -> DataFrame:
    return items.groupBy("sales_month", "category_name_english").agg(
        F.countDistinct("order_id").alias("total_orders"),
        F.count(F.lit(1)).alias("total_items"),
        F.round(F.sum("total_item_value"), 2).alias("total_revenue_brl"),
        F.round(F.sum("total_item_value_usd"), 2).alias("total_revenue_usd"),
        F.round(F.avg("price"), 2).alias("avg_item_price_brl"),
    )


def build_seller_performance(items: DataFrame, order_facts: DataFrame, sellers: DataFrame) -> DataFrame:
    volume = items.groupBy("seller_id").agg(
        F.countDistinct("order_id").alias("total_orders"),
        F.count(F.lit(1)).alias("total_items"),
        F.round(F.sum("total_item_value"), 2).alias("total_revenue_brl"),
    )
    quality = (items.select("seller_id", "order_id").distinct().join(order_facts, "order_id")
               .groupBy("seller_id").agg(*_delivery_and_review_metrics()))
    return (volume.join(quality, "seller_id")
            .join(sellers.select("seller_id", F.col("state").alias("seller_state")), "seller_id", "left")
            .select("seller_id", "seller_state", "total_orders", "total_items", "total_revenue_brl",
                    "avg_review_score", "avg_delivery_days", "late_delivery_rate"))


def build_state_delivery_summary(order_facts: DataFrame, customers: DataFrame) -> DataFrame:
    return (order_facts.join(customers.select("customer_id", "customer_unique_id", "state"), "customer_id")
            .groupBy(F.col("state").alias("customer_state")).agg(
                F.countDistinct("customer_unique_id").alias("total_customers"),
                F.count(F.lit(1)).alias("total_orders"),
                F.round(F.sum("revenue_brl"), 2).alias("total_revenue_brl"),
                *_delivery_and_review_metrics())
            .select("customer_state", "total_customers", "total_orders", "total_revenue_brl",
                    "avg_delivery_days", "late_delivery_rate", "avg_review_score"))


def build_summaries(clean: dict[str, DataFrame]) -> dict[str, DataFrame]:
    orders = sales_orders(clean["orders"])
    items = _sales_items(clean, orders)
    facts = _order_facts(clean, orders, items)

    mart = {
        "daily_sales": build_daily_sales(items),
        "monthly_category_sales": build_monthly_category_sales(items),
        "seller_performance": build_seller_performance(items, facts, clean["sellers"]),
        "state_delivery_summary": build_state_delivery_summary(facts, clean["customers"]),
    }
    # localCheckpoint memutus lineage yang panjang (alasannya ada di RuleSet.finish)
    mart = {name: df.localCheckpoint() for name, df in mart.items()}
    for name, df in mart.items():
        logger.info("mart.%-24s : %7s baris", name, f"{df.count():,}")
    validate_summaries(mart, clean)
    return mart
