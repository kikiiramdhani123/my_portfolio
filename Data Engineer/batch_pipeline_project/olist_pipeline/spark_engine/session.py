"""Membuat SparkSession lokal (Windows/Linux/macOS)."""

import hashlib
import logging
import os
import sys
import warnings
from pathlib import Path

import requests
from pyspark.sql import SparkSession

from olist_pipeline.config import (
    JARS_DIR,
    JDBC_DRIVER_SHA256,
    JDBC_DRIVER_URL,
    JDBC_DRIVER_VERSION,
    SPARK_DRIVER_MEMORY,
    SPARK_MASTER,
    SPARK_SHUFFLE_PARTITIONS,
)

logger = logging.getLogger(__name__)


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def ensure_jdbc_driver() -> Path:
    """Unduh driver JDBC PostgreSQL sekali, lalu cek checksum setiap kali dipakai.

    Jar ini ikut jalan di JVM dengan akses penuh ke database, jadi file yang sudah ada di
    folder jars/ juga dicek, bukan cuma saat pertama diunduh.
    """
    jar = JARS_DIR / f"postgresql-{JDBC_DRIVER_VERSION}.jar"
    if jar.exists():
        if _sha256(jar.read_bytes()) != JDBC_DRIVER_SHA256:
            raise RuntimeError(f"Checksum {jar} tidak cocok. Hapus file itu supaya diunduh ulang.")
        return jar

    logger.info("Mengunduh driver JDBC PostgreSQL %s dari Maven Central", JDBC_DRIVER_VERSION)
    response = requests.get(JDBC_DRIVER_URL, timeout=60)
    response.raise_for_status()
    if _sha256(response.content) != JDBC_DRIVER_SHA256:
        raise RuntimeError(f"Checksum driver JDBC tidak cocok: {JDBC_DRIVER_URL}")
    JARS_DIR.mkdir(exist_ok=True)
    jar.write_bytes(response.content)
    return jar


def get_spark(app_name: str = "olist-batch-pipeline", master: str = SPARK_MASTER,
              driver_memory: str = SPARK_DRIVER_MEMORY) -> SparkSession:
    # PySpark 4.2 belum resmi mendukung pandas 3. Risikonya ditutup dengan test ekuivalensi.
    warnings.filterwarnings("ignore", message="PySpark does not yet fully support pandas")
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    os.environ.setdefault("PYSPARK_DRIVER_PYTHON", sys.executable)
    jar = ensure_jdbc_driver().as_posix()

    spark = (
        SparkSession.builder.master(master).appName(app_name)
        .config("spark.driver.memory", driver_memory)
        .config("spark.sql.shuffle.partitions", SPARK_SHUFFLE_PARTITIONS)
        # extraClassPath, bukan spark.jars, supaya tidak butuh winutils.exe di Windows
        .config("spark.driver.extraClassPath", jar)
        # Timestamp Olist tidak punya zona waktu. Dengan TIMESTAMP biasa nilainya bisa bergeser
        # mengikuti zona waktu sesi saat ditulis ke database.
        .config("spark.sql.timestampType", "TIMESTAMP_NTZ")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.enabled", "false")
        .config("spark.ui.showConsoleProgress", "false")
        .config("spark.sql.execution.arrow.pyspark.enabled", "true")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("ERROR")
    return spark
