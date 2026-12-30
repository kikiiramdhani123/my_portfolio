-- =============================================================================
-- 00_schemas.sql
-- Membuat schema untuk tiap layer (lihat docs/design.md).
--   raw     : salinan data sumber apa adanya (semua TEXT)
--   clean   : data bersih, bertipe benar, ber-PK/FK
--   mart    : tabel ringkasan (agregasi) untuk analis
--   staging : tabel sementara untuk engine PySpark, dibuat dan dihapus otomatis
--             (lihat olist_pipeline/spark_engine/load.py)
-- Aman dijalankan berulang kali (IF NOT EXISTS).
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS clean;
CREATE SCHEMA IF NOT EXISTS mart;
CREATE SCHEMA IF NOT EXISTS staging;
