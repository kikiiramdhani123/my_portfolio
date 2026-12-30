-- =============================================================================
-- 05_pipeline_role.sql (opsional)
-- User database khusus untuk pipeline, supaya pipeline tidak jalan pakai superuser postgres.
-- Jalankan sebagai superuser SETELAH file 00-03, lewat psql:
--     psql -U postgres -d olist -f sql/05_pipeline_role.sql
-- Lalu set password-nya (tidak ditulis di file ini supaya tidak ikut ter-commit):
--     psql -U postgres -d olist -c "\password olist_pipeline"
-- dan ganti user di DATABASE_URI (.env) menjadi olist_pipeline.
-- =============================================================================

CREATE ROLE olist_pipeline LOGIN;

GRANT CONNECT ON DATABASE :"DBNAME" TO olist_pipeline;
GRANT USAGE ON SCHEMA raw, clean, mart TO olist_pipeline;

-- Pipeline hanya butuh baca, tambah, dan kosongkan tabel. Tidak boleh DROP/ALTER tabel buatan DDL.
GRANT SELECT, INSERT, TRUNCATE ON ALL TABLES IN SCHEMA raw, clean, mart TO olist_pipeline;

-- Engine Spark membuat dan menghapus tabel sementara di schema staging
GRANT USAGE, CREATE ON SCHEMA staging TO olist_pipeline;

-- Analis cukup baca mart (contoh, aktifkan kalau perlu):
-- CREATE ROLE olist_analyst LOGIN;
-- GRANT USAGE ON SCHEMA mart TO olist_analyst;
-- GRANT SELECT ON ALL TABLES IN SCHEMA mart TO olist_analyst;
