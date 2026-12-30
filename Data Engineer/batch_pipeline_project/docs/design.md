# Design: Olist Batch Pipeline

Cara aturan di [data_rules.md](data_rules.md) diimplementasikan, beserta alasan di balik setiap keputusan.

## 1. Arsitektur

```mermaid
flowchart LR
    subgraph Sumber
        CSV[(9 file CSV<br/>data/)]
        API[[Frankfurter API<br/>kurs BRL→USD]]
    end
    subgraph Python
        E[pandas_engine/extract.py]
        T[pandas_engine/transform.py]
        L[pandas_engine/load.py]
    end
    subgraph PostgreSQL
        R[(schema raw)]
        C[(schema clean)]
        M[(schema mart)]
    end
    CSV --> E
    API --> E
    E -- DataFrame mentah --> L
    L -- 1. load raw --> R
    E -- DataFrame mentah --> T
    T -- DataFrame bersih --> L
    L -- 2. load clean --> C
    T -- DataFrame agregat --> L
    L -- 3. load mart --> M
```

Urutan di `main.py`:

```
extract  →  load_raw  →  transform (clean)  →  load_clean  →  transform (summary)  →  load_mart
```

### Keputusan desain

| Keputusan | Alasan |
|---|---|
| **3 layer: raw → clean → mart** (pola *medallion*: bronze/silver/gold) | Raw menyimpan bukti apa yang diterima dari sumber. Kalau ada bug di transform, kita cukup perbaiki dan jalankan ulang tanpa ambil data lagi. Mart memisahkan kebutuhan analis dari detail teknis. |
| **Satu database, tiga schema** (`raw`, `clean`, `mart`) | Pemisahan jelas tanpa repot mengelola banyak database. Hak akses bisa diatur per schema (contoh: analis hanya boleh baca `mart`). |
| **Tabel dibuat eksplisit lewat DDL (`sql/`), bukan dibuat otomatis oleh `pandas.to_sql`** | `to_sql` yang membuat tabel sendiri akan menebak tipe (`TEXT`, `BIGINT`, `DOUBLE`), tidak membuat primary key/foreign key/constraint, dan zip code bisa kehilangan angka nol di depan. DDL eksplisit = **kontrak skema** yang bisa direview dan di-versioning. |
| **Raw: semua kolom `TEXT`** | Layer raw tidak boleh gagal hanya karena satu nilai aneh. Validasi tipe adalah tugas layer clean. |
| **Full refresh (`TRUNCATE` + insert)** | Dataset statis dan kecil (±1,5 juta baris total), jadi full refresh paling sederhana dan otomatis idempotent. Incremental load baru sepadan untuk data yang terus bertambah. |
| **`TRUNCATE` semua tabel satu layer dalam satu statement, tanpa `CASCADE`** | PostgreSQL mengizinkan TRUNCATE tabel induk jika semua tabel anaknya ikut di statement yang sama. `CASCADE` justru berbahaya: tabel lain di luar daftar yang punya FK ke sini akan ikut kosong diam-diam. |
| **Dua lapis validasi: quality check Python + constraint DB** | Quality check memberi laporan lengkap (semua pelanggaran sekaligus, sebelum menyentuh DB). Constraint DB adalah jaring pengaman terakhir jika ada data yang lolos atau ditulis oleh proses lain. |
| **Satu transaksi per layer** | Kalau load clean gagal di tabel ke-7, tabel 1–6 ikut di-rollback. Database tidak pernah berisi data setengah jadi. |
| **Load raw pakai `COPY`, clean/mart pakai `to_sql(if_exists="append")`** | `COPY` adalah cara tercepat memasukkan data massal ke PostgreSQL (penting untuk 1 juta baris geolocation). `append` (bukan `replace`) dipakai agar tabel hasil DDL tidak di-drop oleh pandas. |
| **Transform = pure function** | `def transform_orders(df) -> df`. Tidak ada akses database di dalamnya, sehingga mudah di-unit test. |
| **Mart dihitung di pandas** | Tujuan portofolio adalah menunjukkan kemampuan transformasi Python. (Alternatif yang juga umum di industri: `INSERT ... SELECT` di SQL / dbt.) |

## 2. Struktur Folder

```
batch_pipeline_project/
├── main.py                 # menjalankan pipeline (--engine pandas|spark)
├── olist_pipeline/
│   ├── config.py           # path, daftar file, URL API, batas validasi, konfigurasi Spark
│   ├── db.py               # koneksi PostgreSQL + whitelist nama tabel (dipakai kedua engine)
│   ├── pandas_engine/
│   │   ├── extract.py      # baca CSV + panggil API
│   │   ├── transform.py    # cleaning + kolom kalkulasi (raw -> clean)
│   │   ├── summary.py      # agregasi (clean -> mart)
│   │   ├── quality.py      # data quality check sebelum load
│   │   └── load.py         # load ke raw/clean/mart
│   └── spark_engine/       # engine PySpark (§9), file dan aturannya sama dengan pandas_engine
│       ├── session.py      # SparkSession + driver JDBC (tanpa winutils.exe)
│       ├── extract.py, transform.py, summary.py, quality.py, load.py
│       └── rows.py         # simpan jumlah baris supaya tidak count() berulang
├── sql/                    # DDL, dijalankan manual sekali
│   ├── 00_schemas.sql
│   ├── 01_raw_tables.sql
│   ├── 02_clean_tables.sql
│   ├── 03_mart_tables.sql
│   ├── 04_verify.sql       # verifikasi setelah run
│   └── 05_pipeline_role.sql   # user database khusus pipeline (opsional)
├── tests/                  # unit, mutation, regression, ekuivalensi pandas vs Spark
├── benchmark/              # pengukuran pandas vs Spark
├── docs/                   # data_rules.md, design.md (dokumen ini), pandas_vs_pyspark.md
├── data/                   # CSV Kaggle (tidak di-commit)
├── requirements.txt
├── .env                    # DATABASE_URI (rahasia, tidak di-commit)
└── .env.example
```

## 3. Model Data

### 3.1 Layer raw

Satu tabel per sumber, nama kolom **sama persis** dengan header CSV (termasuk typo `lenght`), semua `TEXT`,
ditambah `_loaded_at TIMESTAMPTZ DEFAULT now()`.

| Tabel | Sumber |
|---|---|
| `raw.customers` | `olist_customers_dataset.csv` |
| `raw.geolocation` | `olist_geolocation_dataset.csv` |
| `raw.orders` | `olist_orders_dataset.csv` |
| `raw.order_items` | `olist_order_items_dataset.csv` |
| `raw.order_payments` | `olist_order_payments_dataset.csv` |
| `raw.order_reviews` | `olist_order_reviews_dataset.csv` |
| `raw.products` | `olist_products_dataset.csv` |
| `raw.sellers` | `olist_sellers_dataset.csv` |
| `raw.category_translation` | `product_category_name_translation.csv` |
| `raw.exchange_rates` | Frankfurter API |

### 3.2 Layer clean: ERD

```mermaid
erDiagram
    customers ||--o{ orders : "melakukan"
    orders ||--|{ order_items : "berisi"
    orders ||--o{ order_payments : "dibayar dengan"
    orders ||--o{ order_reviews : "direview"
    products ||--o{ order_items : "dijual sebagai"
    sellers ||--o{ order_items : "menjual"
    category_translation ||--o{ products : "menerjemahkan"
    geolocation |o..o{ customers : "zip_code_prefix (tanpa FK)"
    geolocation |o..o{ sellers : "zip_code_prefix (tanpa FK)"
    exchange_rates |o..o{ orders : "purchase_date = rate_date (tanpa FK)"

    customers {
        varchar customer_id PK
        varchar customer_unique_id
        varchar zip_code_prefix
        varchar city
        char state
    }
    sellers {
        varchar seller_id PK
        varchar zip_code_prefix
        varchar city
        char state
    }
    geolocation {
        varchar zip_code_prefix PK
        float lat
        float lng
        varchar city
        char state
    }
    category_translation {
        varchar category_name PK
        varchar category_name_english
    }
    products {
        varchar product_id PK
        varchar category_name FK
        varchar category_name_english
        int name_length
        int description_length
        int photos_qty
        int weight_g
        int length_cm
        int height_cm
        int width_cm
        int volume_cm3 "kalkulasi"
    }
    orders {
        varchar order_id PK
        varchar customer_id FK
        varchar order_status
        timestamp purchase_at
        timestamp approved_at
        timestamp delivered_carrier_at
        timestamp delivered_customer_at
        date estimated_delivery_date
        date purchase_date "kalkulasi"
        int delivery_days "kalkulasi"
        int delivery_delay_days "kalkulasi"
        boolean is_late "kalkulasi"
    }
    order_items {
        varchar order_id PK,FK
        smallint order_item_id PK
        varchar product_id FK
        varchar seller_id FK
        timestamp shipping_limit_at
        numeric price
        numeric freight_value
        numeric total_item_value "kalkulasi"
    }
    order_payments {
        varchar order_id PK,FK
        smallint payment_sequential PK
        varchar payment_type
        smallint payment_installments
        numeric payment_value
    }
    order_reviews {
        varchar review_id PK
        varchar order_id PK,FK
        smallint review_score
        text comment_title
        text comment_message
        date creation_date
        timestamp answer_at
        boolean has_comment "kalkulasi"
        numeric response_hours "kalkulasi"
    }
    exchange_rates {
        date rate_date PK
        numeric brl_to_usd
        boolean is_filled
    }
```

**Kenapa geolocation & exchange_rates tidak pakai foreign key?** Tidak semua zip code customer/seller ada di tabel
geolocation, dan kurs adalah data referensi yang di-join berdasarkan tanggal. Memaksakan FK justru akan membuang
customer yang valid. Relasinya tetap ada secara logika (garis putus-putus), hanya tidak di-enforce database.

### 3.3 Layer mart

```mermaid
erDiagram
    daily_sales {
        date sales_date PK
        int total_orders
        int total_items
        numeric item_revenue_brl
        numeric freight_revenue_brl
        numeric total_revenue_brl
        numeric total_revenue_usd
        numeric avg_order_value_brl
    }
    monthly_category_sales {
        date sales_month PK
        varchar category_name_english PK
        int total_orders
        int total_items
        numeric total_revenue_brl
        numeric total_revenue_usd
        numeric avg_item_price_brl
    }
    seller_performance {
        varchar seller_id PK
        char seller_state
        int total_orders
        int total_items
        numeric total_revenue_brl
        numeric avg_review_score
        numeric avg_delivery_days
        numeric late_delivery_rate
    }
    state_delivery_summary {
        char customer_state PK
        int total_customers
        int total_orders
        numeric total_revenue_brl
        numeric avg_delivery_days
        numeric late_delivery_rate
        numeric avg_review_score
    }
```

Definisi metrik (berlaku untuk semua tabel mart):

- **Order yang dihitung** = `order_status NOT IN ('canceled', 'unavailable')`.
- **Revenue** dihitung dari `order_items` (`price + freight_value`), bukan dari `order_payments`, agar bisa dipecah per
  kategori & seller (payment hanya tercatat per order).
- **Revenue USD** = revenue BRL × `brl_to_usd` pada `purchase_date`.
- **Metrik pengiriman** (`avg_delivery_days`, `late_delivery_rate`) hanya dari order `order_status = 'delivered'`
  yang punya `delivered_customer_at`.
- **`late_delivery_rate`** = jumlah order `is_late = true` / jumlah order pada definisi di atas.
- **Skor review per order** = review **terakhir** (berdasarkan `answer_at`, lalu `creation_date`), karena 547 order
  punya > 1 review dan 202 di antaranya skornya berbeda. Skor terakhir mencerminkan pendapat akhir customer.
- **`avg_review_score`** dihitung per order unik (satu order bisa punya >1 seller, review-nya dihitung untuk setiap seller tersebut).
- **`total_customers`** memakai `customer_unique_id` (satu orang bisa punya beberapa `customer_id`).
- **Cakupan baris**: `daily_sales` hanya berisi tanggal yang ada penjualannya (rata-rata nilai order di hari tanpa
  penjualan tidak terdefinisi); `seller_performance` hanya berisi seller dengan ≥ 1 order penjualan; semua metrik
  `state_delivery_summary` (termasuk review) dihitung dari order penjualan.
- **`total_orders` per kategori / per seller** = jumlah order unik. Karena satu order bisa berisi beberapa kategori
  atau seller, jumlahnya di seluruh baris bisa lebih besar dari total order. Ini wajar, bukan double counting revenue.
- **Pembulatan** mengikuti tipe kolom DDL: uang 2 desimal, rata-rata hari & skor 2 desimal, rate 4 desimal.

**Validasi mart** (`validate_summaries`), rekonsiliasi lintas tabel:

```
SUM(daily.total_revenue_brl) = SUM(monthly_category.total_revenue_brl) = SUM(seller.total_revenue_brl)
  = SUM(state.total_revenue_brl) = SUM(clean.order_items.total_item_value untuk order penjualan)
SUM(daily.total_orders) = SUM(state.total_orders) = jumlah order penjualan
```

## 4. Aturan Transformasi per Tabel

| Tabel clean | Duplikat | Missing value | Format tanggal & teks | Kalkulasi | Filter / koreksi invalid |
|---|---|---|---|---|---|
| `category_translation` | by PK | tambah terjemahan manual (`pc_gamer`, `portateis_…`, `unknown`); kategori lain tanpa terjemahan → nama asli | – | – | – |
| `geolocation` | drop duplikat penuh, lalu **1 baris per zip**: median lat/lng, city & state terbanyak (*mode*; seri → urut abjad) | – | city dinormalisasi **sebelum** mode, agar `são paulo` & `sao paulo` dihitung sebagai satu kota | – | buang koordinat di luar Brasil: lat −33,75…5,27; lng −73,99…−34,79 |
| `customers`, `sellers` | by PK | – | city dinormalisasi; city invalid → singkatan dikenal (`sbc`) atau kota geolocation dari zip, jika tidak ada → `NULL` | – | – |
| `products` | by PK | kategori kosong → `unknown`; dimensi kosong → tetap `NULL` | rename kolom typo `lenght` → `length` | `volume_cm3` | berat 0 → `NULL` |
| `orders` | by PK | timestamp kosong → tetap `NULL` | 4 kolom → `TIMESTAMP` (`*_at`), estimasi → `DATE` | `purchase_date`, `delivery_days`, `delivery_delay_days`, `is_late` | carrier di luar `[max(purchase, approved), delivered]` → `NULL`; buang jika delivered/approved < purchase; buang order tanpa item yang statusnya bukan `canceled`/`unavailable` |
| `order_items` | by PK | – | `shipping_limit_at` → `TIMESTAMP` | `total_item_value` | `shipping_limit_at` > purchase + 90 hari → `NULL`; buang jika `price <= 0`, `freight_value < 0`, product/seller tidak dikenal, atau order induk dibuang |
| `order_payments` | by PK | – | – | – | buang `payment_value <= 0` & `not_defined`; installments 0 → 1; buang jika order induk dibuang |
| `order_reviews` | by PK `(review_id, order_id)` | komentar kosong/hanya spasi → `NULL` | `creation_date` → `DATE`, `answer_at` → `TIMESTAMP`; spasi komentar dirapikan | `has_comment`, `response_hours` | buang skor di luar 1–5; buang review yang dibuat sebelum order dibeli; buang jika order induk dibuang |
| `exchange_rates` | by PK | **forward fill** setiap tanggal kalender, `is_filled = true` | `rate_date` → `DATE` | – | buang kurs ≤ 0 |

**Normalisasi nama kota** (`normalize_city`), berurutan:
huruf kecil → `´`/`’` jadi `'` → buang aksen (Unicode NFKD) → buang keterangan dalam kurung → ambil bagian sebelum
`/` atau `,` → buang karakter selain `a-z 0-9 ' - .` (membersihkan karakter rusak seperti `£`) → spasi tunggal.
Kota dianggap invalid jika mengandung `@`, seluruhnya angka, atau hanya 2 huruf (kode negara bagian).

**Data quality check** (`pandas_engine/quality.py`). Dijalankan setelah transform dan sebelum load. Isinya
mencerminkan constraint DDL (PK unik, FK, CHECK), ditambah aturan yang tidak bisa ditulis sebagai CHECK karena
melibatkan dua tabel (contoh: review tidak boleh lebih awal dari tanggal beli order-nya). Satu check gagal = pipeline berhenti.

Urutan load clean (induk → anak): `category_translation` → `geolocation` → `customers` → `sellers` → `products`
→ `exchange_rates` → `orders` → `order_items` → `order_payments` → `order_reviews`.

## 5. Antarmuka Modul

```python
# pandas_engine/extract.py
def extract_all(data_dir: Path) -> dict[str, pd.DataFrame]: ...            # entry point: 9 CSV + 1 API
def extract_csv_files(data_dir: Path) -> dict[str, pd.DataFrame]: ...      # key = nama tabel raw
def extract_exchange_rates(start: date, end: date) -> pd.DataFrame: ...
def get_order_date_range(orders: pd.DataFrame) -> tuple[date, date]: ...   # rentang kurs yang diambil

# pandas_engine/transform.py
def transform_all(raw: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]: ...   # → tabel clean (+ quality check)

# pandas_engine/summary.py
def build_summaries(clean: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]: ... # → tabel mart (+ quality check)
# + satu fungsi per tabel: transform_orders(df, ...), transform_products(df, translation), ...
def normalize_city(cities: pd.Series) -> pd.Series: ...

# pandas_engine/quality.py
def validate_clean(clean: dict[str, pd.DataFrame]) -> None: ...   # raise DataQualityError jika ada check gagal
def validate_summaries(mart: dict[str, pd.DataFrame], clean: dict[str, pd.DataFrame]) -> None: ...

# db.py
def get_engine() -> Engine: ...                    # driver psycopg 3 (default SQLAlchemy 2.1 untuk postgresql://)
def check_connection(engine: Engine) -> None: ...
def qualified_table(engine, schema: str, table: str) -> str: ...   # tolak tabel yang tidak terdaftar

# pandas_engine/load.py
def load_raw(engine, frames: dict[str, pd.DataFrame]) -> None: ...
def load_tables(engine, schema: str, frames: dict[str, pd.DataFrame], order: list[str]) -> None: ...

# spark_engine/*: nama fungsi sama, menerima/mengembalikan pyspark.sql.DataFrame
def get_spark(app_name, master, driver_memory) -> SparkSession: ...
def extract_all(spark, data_dir) -> dict[str, DataFrame]: ...
def transform_all(spark, raw) -> dict[str, DataFrame]: ...
def build_summaries(clean) -> dict[str, DataFrame]: ...
def load_layer(engine, schema, frames, order) -> None: ...      # staging -> satu transaksi (§9.2)
```

## 6. Error Handling & Logging

- Modul `logging` standar, format: `2026-10-19 10:00:00 | INFO | transform | orders: 99441 → 99441 (dibuang 0)`.
- Setiap aturan filter/koreksi mencatat jumlah baris yang terdampak.
- `main.py` membungkus tiap tahap dengan pengukur durasi (`StageTimer`) dan menutup run dengan ringkasan
  durasi & jumlah baris per layer. Exit code: `0` sukses, `1` gagal.
- Dua jenis kegagalan dibedakan di log: `DataQualityError` (data melanggar aturan, detail sudah ada di log quality,
  tanpa traceback) vs exception lain (bug/infrastruktur, dengan traceback lengkap).
- Koneksi database memakai `connect_timeout` 10 detik. Tanpa itu, database yang mati membuat pipeline menggantung
  sesuai timeout bawaan OS (terukur 260 detik di Windows) sebelum gagal.
- API: `requests` + timeout 30 detik + retry 3× dengan jeda 2, 4, 8 detik. Hanya error sementara
  (timeout, koneksi putus, HTTP 5xx) yang di-retry; HTTP 4xx langsung gagal karena retry tidak akan membantu.
- Rentang kurs diambil mulai 7 hari sebelum order pertama, karena order pertama (2016-09-04) jatuh di hari Minggu
  dan forward fill butuh kurs hari kerja sebelumnya.

## 7. Keamanan

Walaupun ini proyek portofolio, kodenya ditulis dengan kebiasaan yang sama seperti proyek sungguhan.

| Risiko | Penanganan |
|---|---|
| SQL injection lewat nilai data | Tidak ada nilai data yang disusun ke string SQL. Raw pakai `COPY` (psycopg), clean/mart pakai `to_sql` (parameterized), query lain pakai bind parameter (`:s`). |
| SQL injection lewat nama tabel | Nama tabel tidak bisa dikirim sebagai parameter, jadi harus disusun sebagai string. Semua nama tabel dicek ke whitelist `config.PIPELINE_TABLES` lalu di-quote (`db.qualified_table`, `psycopg.sql.Identifier`). |
| Kredensial bocor | `DATABASE_URI` hanya dibaca dari `.env`, yang ada di `.gitignore`. Log menampilkan URL dengan password disensor. URL JDBC untuk Spark tidak memuat user/password (dikirim sebagai opsi terpisah). |
| Hak akses database berlebihan | `sql/05_pipeline_role.sql` membuat user khusus pipeline yang hanya boleh SELECT/INSERT/TRUNCATE di schema pipeline, bukan superuser `postgres`. |
| Koneksi database tanpa enkripsi | `sslmode` di `DATABASE_URI` (misalnya `?sslmode=require`) dipakai oleh psycopg dan ikut diteruskan ke URL JDBC Spark. |
| File jar dipalsukan | Driver JDBC dicek SHA-256 saat diunduh dan setiap kali dipakai. |
| Respons API tidak sesuai | API dipanggil lewat HTTPS dengan timeout. Bentuk respons dicek sebelum dipakai, dan nilai kurs tetap divalidasi lagi di transform. |
| Dependency berubah diam-diam | Semua versi di `requirements.txt` di-pin. |

## 8. Strategi Pengujian

| Jenis | Apa yang diuji | Alat |
|---|---|---|
| Unit test | Setiap aturan transform dengan dataset mini buatan sendiri (`tests/sample_data.py`: 5 order, masing-masing membawa anomali tertentu); nilai mart dibandingkan dengan angka hitungan manual | `pytest` |
| Mutation test | Anomali disuntik ke data yang sudah bersih → `validate_clean` / `validate_summaries` WAJIB gagal | `pytest` |
| Regression test | Dataset Olist lengkap (kurs sintetis, tanpa internet): jumlah baris clean & mart harus sama dengan run yang sudah diverifikasi | `pytest -m slow` |
| Verifikasi database | Aturan lintas tabel, rekonsiliasi revenue, dan perhitungan ulang mart dengan SQL murni (`sql/04_verify.sql`) | SQL di DBMS |
| Uji jalur gagal | DB mati, password salah, API mati, quality gagal → exit code 1 & layer clean/mart tetap utuh | manual |
| Ekuivalensi engine | Dataset mini & lengkap diproses pandas dan Spark → 14 tabel dibandingkan sel per sel (`tests/equivalence.py`) | `pytest -m spark` |
| Mutation test Spark | 28 anomali yang sama dengan versi pandas wajib tertangkap quality check Spark | `pytest -m spark` |
| Benchmark | Waktu per tahap, memori puncak Python + JVM, CPU; data ×1 (end-to-end) dan ×1/×3/×6 (tanpa DB) | `benchmark/` |

Unit test sengaja tidak menyentuh database: test yang memakai database sungguhan akan meng-TRUNCATE data
milik pengguna. Perilaku load (transaksi, rollback, constraint) diverifikasi manual.

## 9. Engine PySpark

Engine kedua dengan aturan bisnis identik, dipilih lewat `python main.py --engine spark`. Tujuannya membandingkan
kedua pendekatan secara terukur (hasil: [pandas_vs_pyspark.md](pandas_vs_pyspark.md)), bukan
menggantikan engine pandas.

### 9.1 Arsitektur

```mermaid
flowchart LR
    CSV[(CSV)] -- "spark.read.csv<br/>multiLine + escape" --> R[Spark DataFrame<br/>string + _row_id<br/>cache]
    API[[API kurs]] -- "requests (dipakai ulang)<br/>→ Arrow" --> R
    R --> T["RuleSet per tabel<br/>flag lazy → 1 agregasi<br/>localCheckpoint"]
    T --> Q[quality: 1 agregasi<br/>per tabel]
    Q --> ST[(schema staging<br/>JDBC paralel)]
    ST -- "1 transaksi:<br/>TRUNCATE + INSERT SELECT" --> PG[(raw / clean / mart)]
```

### 9.2 Keputusan desain

| Keputusan | Alasan |
|---|---|
| **Load lewat schema `staging` + satu transaksi** | Spark JDBC menulis setiap partisi dengan koneksi & transaksinya sendiri: gagal di tengah = tabel setengah jadi. Mode `overwrite` juga men-DROP tabel beserta constraint DDL. Spark menulis paralel ke staging, lalu satu transaksi PostgreSQL `TRUNCATE` + `INSERT ... SELECT` ke target (constraint tetap diperiksa). Harganya: data ditulis dua kali. |
| **`reWriteBatchedInserts=true` + batch 10.000** | Tanpa opsi driver ini, batch JDBC tetap dikirim sebagai ribuan `INSERT` terpisah. |
| **`RuleSet`: aturan = kolom flag lazy, dihitung dalam 1 agregasi** | Di pandas menghitung baris terdampak gratis; di Spark setiap `count()` = 1 job (±0,6 dtk overhead tetap di mesin uji). 80+ aturan × 1 job akan sangat lambat. |
| **Flag tidak saling mereferensi** | Versi awal `alive_n = alive_(n-1) AND NOT flag_n` (dengan `flag_n` juga memakai `alive_(n-1)`) membuat optimizer meng-inline ekspresi berlipat 2^n → `OutOfMemoryError` saat menyusun rencana kueri, bahkan untuk 5 baris. |
| **`localCheckpoint()` setelah setiap tabel** | `cache()` menyimpan data tapi rencana kueri tetap membawa seluruh riwayat hulu (lineage). Tabel hilir membawa rencana raksasa → `count()` 2 baris butuh 10 detik, lalu OOM. Checkpoint memutus lineage. |
| **Duplikat penuh dengan `groupBy`, bukan window** | Window harus mengurutkan seluruh baris berdasarkan semua kolom (1 juta baris geolocation); `groupBy` cukup hash. |
| **Kolom `_row_id` dari extract** | Spark tidak punya urutan baris. Tanpa ini, "simpan duplikat yang pertama" tidak deterministik. `multiLine=True` membuat 1 file = 1 partisi, sehingga ID = urutan baris di file. |
| **`multiLine=True`, `escape='"'`, `mode=FAILFAST`** | Opsi default membaca 104.162 baris review (seharusnya 99.224) tanpa error: komentar berisi baris baru & kutip ganda. |
| **Logika tiga nilai: semua kondisi dibungkus `_true()`** | Di Spark `NULL > 0 = NULL` dan `NOT NULL = NULL`; di pandas `NaN > 0 = False`. Tanpa penyamaan, aturan "buang jika tidak valid" melewatkan nilai kosong. |
| **Uang dalam `DecimalType`** | Aritmetika desimal eksak (pandas memakai float64). Akibatnya kolom hasil `ROUND(x, 2)` bisa beda 1 sen dari pandas (aturan pembulatan berbeda), masih di dalam toleransi. |
| **`TIMESTAMP_NTZ` + zona waktu sesi UTC** | Waktu Olist tanpa zona waktu. Tipe `TIMESTAMP` default Spark diinterpretasikan memakai zona waktu sesi dan bisa bergeser. |
| **Tanpa Python UDF / RDD Python** | Di Windows proses worker Python tidak bisa di-fork/dipakai ulang: `createDataFrame(list)` 3 baris memicu 14 `python.exe` baru (±55 detik). Normalisasi kota memakai `F.translate` dengan tabel padanan yang dibangun sekali dari `unicodedata`. |
| **Driver JDBC di classpath JVM, diunduh dari Maven Central + dicek SHA-256** | `spark.jars.packages` di Windows memanggil `chmod` Hadoop yang butuh `winutils.exe` (biner pihak ketiga). |
| **`spark.sql.shuffle.partitions = 16`** | Default 200 partisi = 200 task kecil per shuffle untuk ±1,5 juta baris. |

### 9.3 Ekuivalensi

| Hasil pada dataset lengkap | |
|---|---|
| Identik persis | 9 tabel: category_translation, customers, sellers, products, exchange_rates, orders, order_items, order_payments, state_delivery_summary |
| Beda di dalam toleransi (0 sel di luar toleransi) | 5 tabel: geolocation lat/lng (≤ 1,4·10⁻¹⁴), order_reviews.response_hours, daily/monthly/seller (kolom `ROUND(…, 2)`/`ROUND(…, 4)`, ≤ 1 sen / 0,0001) |
| Verifikasi SQL independen pada data yang dimuat Spark | `sql/04_verify.sql`: 0 pelanggaran, revenue R$ 15.735.527,03 (sama dengan pandas), 0 baris berbeda |

## 10. Pengembangan Lanjutan

Scheduler (Airflow/Prefect), incremental load berdasarkan `order_purchase_timestamp`, Docker Compose untuk
PostgreSQL, data quality framework (Great Expectations), dan memindahkan layer mart ke dbt.
