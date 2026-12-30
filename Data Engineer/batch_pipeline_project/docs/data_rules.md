# Aturan Data: Olist Batch Pipeline

Catatan tentang kondisi data sumber, aturan pembersihan yang dipakai, dan anomali yang sengaja
dibiarkan. Cara implementasinya ada di [design.md](design.md).

## Latar belakang

Olist adalah marketplace e-commerce Brasil. Dataset publiknya di Kaggle (sekitar 100 ribu order, 2016-2018)
terdiri dari 9 file CSV yang belum bersih: ada duplikat, nilai kosong, tanggal masih berupa teks, dan beberapa
baris yang isinya tidak masuk akal. Pipeline ini mengubah file mentah itu menjadi tabel PostgreSQL yang bersih,
ditambah tabel ringkasan untuk kebutuhan laporan.

| Istilah | Arti |
|---|---|
| Layer raw | Salinan data sumber apa adanya (semua kolom `TEXT`), untuk audit dan supaya transform bisa diulang tanpa membaca sumber lagi. |
| Layer clean | Data yang sudah dibersihkan, tipenya benar, punya primary key dan foreign key. |
| Layer mart | Tabel ringkasan yang siap dipakai analis atau dashboard. |
| Full refresh | Setiap run, isi tabel dikosongkan lalu diisi ulang. Run pertama dan kedua hasilnya sama. |
| BRL | Real Brasil, mata uang semua transaksi di dataset. |

## Profil data sumber

Hasil profiling awal, yang jadi dasar aturan pembersihan di bawah.

| File | Baris | Temuan |
|---|---:|---|
| `olist_orders_dataset.csv` | 99.441 | Null: `order_approved_at` 160, `order_delivered_carrier_date` 1.783, `order_delivered_customer_date` 2.965. Ada 8 status order. |
| `olist_order_items_dataset.csv` | 112.650 | Bersih. Key `(order_id, order_item_id)` unik. |
| `olist_order_payments_dataset.csv` | 103.886 | 9 baris `payment_value` = 0, 3 baris `payment_type = not_defined`, 2 baris `payment_installments` = 0. |
| `olist_order_reviews_dataset.csv` | 99.224 | `review_id` tidak unik (814 duplikat), jadi key-nya `(review_id, order_id)`. Banyak komentar kosong. |
| `olist_products_dataset.csv` | 32.951 | 610 produk tanpa kategori, 2 produk tanpa dimensi. Nama kolom typo (`lenght`). |
| `olist_customers_dataset.csv` | 99.441 | Bersih. Zip code diawali nol (`01037`), bisa hilang kalau dibaca sebagai angka. |
| `olist_sellers_dataset.csv` | 3.095 | Bersih. |
| `olist_geolocation_dataset.csv` | 1.000.163 | 261.831 baris duplikat penuh. Satu zip code punya banyak koordinat. |
| `product_category_name_translation.csv` | 71 | File pakai BOM. 2 kategori tidak punya terjemahan: `pc_gamer`, `portateis_cozinha_e_preparadores_de_alimentos`. |

Setelah dicek lebih dalam, ternyata ada juga data yang tipenya benar tapi isinya tidak logis:

| Temuan | Jumlah |
|---|---:|
| Order diserahkan ke kurir sebelum dibeli | 166 |
| Order diserahkan ke kurir sebelum pembayaran di-approve (sebaran tipe bayarnya sama dengan populasi, jadi bukan proses bisnis) | 1.359 |
| Order diterima customer sebelum diserahkan ke kurir | 23 |
| Order tanpa item dengan status selain `canceled`/`unavailable` | 8 |
| Review dibuat sebelum order dibeli | 64 |
| Item dengan batas kirim > 90 hari setelah pembelian (paling jauh 1.056 hari, sampai tahun 2020) | 8 |
| Produk dengan berat 0 gram | 4 |
| Komentar review dengan spasi berlebih, baris baru, atau isinya cuma spasi | ~11 ribu |
| Kota seller tidak standar: beraksen, `/sp`, `, brasil`, zip code (`04482255`), email, singkatan (`sbc`) | 27 |
| Kota geolocation beraksen atau rusak (`são paulo`, `sa£o paulo`) | 2.085 varian |
| Zip geolocation dengan lebih dari 1 negara bagian | 8 |

## Extract

- 9 file CSV dibaca dari folder `data/`, semua kolom sebagai teks supaya zip `01037` tidak jadi `1037`.
- File dengan BOM tetap terbaca nama kolomnya dengan benar.
- Kalau file tidak ada atau kolomnya beda dari yang diharapkan, pipeline berhenti dan menyebut nama filenya.
- Kurs harian BRL ke USD diambil dari Frankfurter API untuk rentang tanggal order. Kalau request gagal karena
  timeout, koneksi putus, atau HTTP 5xx, dicoba ulang maksimal 3 kali dengan jeda 2, 4, 8 detik.
- Respons API dicek bentuknya. Kalau tidak sesuai format yang diharapkan, pipeline berhenti.

## Load raw

- Setiap sumber disimpan ke `raw.<nama_sumber>` tanpa mengubah isinya, ditambah kolom `_loaded_at`.
- Full refresh: dijalankan berulang kali hasilnya tetap sama.

## Transform

### Duplikat

- Baris yang duplikat penuh disimpan satu.
- Kalau ada beberapa baris dengan primary key yang sama, yang disimpan baris pertama.
- Geolocation diringkas jadi satu baris per zip code (median koordinat, kota dan negara bagian terbanyak).

### Nilai kosong

- Produk tanpa kategori diisi `unknown`.
- Kategori tanpa terjemahan Inggris diisi terjemahan manual (untuk yang sudah diketahui) atau nama aslinya.
- Atribut angka produk yang kosong tetap `NULL`, bukan 0. Berat 0 gram itu nilai yang salah, bukan "tidak diketahui".
- Timestamp pengiriman yang kosong karena order belum terkirim tetap `NULL`.
- Komentar review yang kosong atau isinya cuma spasi jadi `NULL`, dan `has_comment = false`.
- Tanggal tanpa kurs (akhir pekan, hari libur) pakai kurs hari kerja terakhir dan ditandai `is_filled = true`.

### Format tanggal dan teks

- Kolom waktu jadi `TIMESTAMP` dengan akhiran `_at`, kolom tanggal jadi `DATE` dengan akhiran `_date`.
- Tanggal yang tidak bisa di-parse jadi `NULL` dan jumlahnya dicatat di log.
- Nama kota diseragamkan: huruf kecil, tanpa aksen (`são paulo` jadi `sao paulo`), tanpa karakter rusak,
  tanpa akhiran negara bagian (`maua/sao paulo` jadi `maua`), spasi tunggal.
- Kota seller/customer yang tidak valid (angka, email, kode negara bagian, singkatan) diganti dengan kota dari
  tabel geolocation berdasarkan zip code. Kalau zip-nya tidak ada, jadi `NULL`.
- Komentar review dirapikan: spasi di awal dan akhir dibuang, spasi atau baris baru berulang jadi satu spasi.

### Kolom tambahan

| Kolom | Isi |
|---|---|
| `delivery_days` | Jumlah hari dari pembelian sampai diterima customer |
| `delivery_delay_days`, `is_late` | Selisih dengan estimasi pengiriman, dan apakah terlambat |
| `total_item_value` | `price + freight_value` per item |
| `volume_cm3` | `length x height x width` per produk |
| `response_hours` | Jeda antara review dibuat dan dijawab |
| revenue USD (di mart) | Revenue BRL dikali kurs pada tanggal pembelian |

### Data yang tidak valid

Urutan cara menanganinya:

| Kondisi | Tindakan | Contoh |
|---|---|---|
| Nilainya salah, tapi nilai benarnya bisa dipastikan | Koreksi | cicilan 0 jadi 1 |
| Satu kolom salah, sisanya valid dan kolom itu bukan inti | Jadikan `NULL`, baris tetap disimpan | tanggal serah ke kurir sebelum tanggal beli |
| Barisnya kontradiktif atau tidak lengkap sampai merusak metrik | Buang baris | review dibuat sebelum order dibeli |
| Nilainya ekstrem tapi masih mungkin terjadi | Biarkan | pengiriman 209 hari |

Aturan yang dipakai:

- `payment_value <= 0` atau `payment_type = 'not_defined'`: baris pembayaran dibuang.
- `payment_installments = 0`: dikoreksi jadi 1.
- `review_score` di luar 1-5: review dibuang.
- Koordinat geolocation di luar wilayah Brasil: baris dibuang.
- `delivered_carrier_at` lebih awal dari `purchase_at`/`approved_at`, atau lebih lambat dari `delivered_customer_at`:
  kolom itu saja yang jadi `NULL`.
- `delivered_customer_at` atau `approved_at` lebih awal dari `purchase_at`: order dibuang.
- Order tanpa item yang statusnya bukan `canceled`/`unavailable`: order dibuang.
- Review yang dibuat sebelum order dibeli: review dibuang.
- `shipping_limit_at` lebih dari 90 hari setelah pembelian: jadi `NULL`.
- Berat produk 0 gram: jadi `NULL`.
- Kalau order dibuang, item, payment, dan review miliknya ikut dibuang.
- Setiap aturan mencatat jumlah baris yang kena di log.
- Setelah transform, 121 data quality check dijalankan (PK, FK, domain nilai, urutan waktu, format teks).
  Kalau ada satu saja yang gagal, pipeline berhenti sebelum load.

### Yang sengaja dibiarkan

Dicatat di sini supaya kelihatan bahwa ini keputusan, bukan terlewat.

| Temuan | Alasan |
|---|---|
| 43 order dengan pengiriman > 120 hari (paling lama 209) | Outlier, bukan invalid. Urutan waktunya logis. |
| 249 order dengan total payment beda > 1 BRL dari total item | Payment termasuk bunga cicilan/voucher. Revenue dihitung dari item. |
| 80 order dengan `payment_sequential` tidak berurutan | Itu ID dari sumber. Mengubahnya malah menghilangkan jejak ke data asli. |
| 1 order `delivered` tanpa data payment | Item dan pengirimannya lengkap, revenue dihitung dari item. |
| 8 order `delivered` tanpa `delivered_customer_at`, 14 tanpa `approved_at` | Nilainya hilang, bukan salah. Tidak dihitung di metrik pengiriman. |
| 6 order `canceled` yang punya tanggal diterima | Mungkin diterima lalu dibatalkan/diretur. Tidak masuk revenue maupun metrik pengiriman. |
| 547 order dengan lebih dari 1 review | Semua review disimpan di clean, mart memakai review terakhir. |
| 3.345 customer (`customer_unique_id`) dengan lebih dari 1 `customer_id` | Memang begitu desain sumbernya: `customer_id` dibuat per order. |

## Load clean

- Data disimpan ke `clean.*` dengan tipe data, primary key, foreign key, dan CHECK constraint.
- Tabel induk dimuat sebelum tabel anak.
- Kalau gagal di tengah jalan, seluruh load layer itu di-rollback.

## Mart

| Tabel | Isi |
|---|---|
| `mart.daily_sales` | Penjualan per hari |
| `mart.monthly_category_sales` | Penjualan per bulan per kategori produk |
| `mart.seller_performance` | Volume, revenue, rating, dan ketepatan kirim per seller |
| `mart.state_delivery_summary` | Performa pengiriman per negara bagian customer |

- Revenue hanya dari order yang statusnya bukan `canceled` atau `unavailable`.
- Sebelum di-load, angka mart dicocokkan dengan layer clean: revenue per baris di keempat tabel, jumlah order,
  dan jumlah item harus sama. Domain nilai juga dicek (rate 0-1, skor 1-5, tidak ada angka negatif, PK unik).
  Totalnya 50 check.

## Menjalankan pipeline

- `python main.py` menjalankan semua tahap berurutan. `--engine spark` memakai PySpark dengan aturan yang sama.
- Koneksi database dibaca dari `DATABASE_URI` di file `.env`, tidak pernah ditulis di kode.
- Durasi dan jumlah baris setiap tahap dicatat di log.
- Exit code 1 kalau ada tahap yang gagal.

## Engine PySpark

- Tahap dan aturannya sama persis dengan engine pandas, termasuk jumlah baris per aturan di log dan 171 quality check.
- Hasil 14 tabel clean dan mart dibandingkan sel per sel dengan pandas. Selisih hanya boleh di kolom hasil
  pembulatan (maks 0,01, atau 0,0001 untuk rate) karena pandas pakai float dan Spark pakai Decimal.
- Load ke PostgreSQL tetap atomik per layer dan tidak mengubah tabel atau constraint dari file SQL.
- Bisa jalan di Windows tanpa `winutils.exe`.
- Ada benchmark untuk membandingkan kedua engine (waktu per tahap, memori puncak, waktu CPU).

## Di luar cakupan

- Scheduler (Airflow/cron), pipeline dijalankan manual.
- Incremental load, semua tabel di-refresh penuh.
- Dashboard.
