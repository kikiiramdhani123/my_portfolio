# pandas vs PySpark: Perbandingan Terukur untuk Pipeline Olist

> Pipeline yang sama ditulis dua kali: `olist_pipeline/pandas_engine/` dan `olist_pipeline/spark_engine/`.
> Keduanya menerapkan aturan bisnis yang **identik** (lihat [data_rules.md](data_rules.md)), dan hasilnya dibuktikan sama sebelum
> performanya dibandingkan. Semua angka di dokumen ini berasal dari `benchmark/results/*.json`
> dan bisa diulang dengan perintah di [§9](#9-cara-mengulang-benchmark).

## 1. Ringkasan

| Pertanyaan | Jawaban singkat |
|---|---|
| Mana yang lebih cepat untuk dataset ini? | **pandas, 3,0× lebih cepat** end-to-end (65,8 vs 196,1 detik) |
| Mana yang lebih hemat memori? | **pandas, 6,8× lebih hemat** (541 vs 3.687 MB) |
| Mana yang lebih hemat CPU? | **pandas, 7,8× lebih hemat** (61 vs 474 detik CPU) |
| Apakah hasilnya sama? | **Ya.** 9 dari 14 tabel identik persis; 5 tabel berbeda hanya karena pembulatan (≤ 1 sen), 0 sel di luar toleransi |
| Apakah Spark menyusul saat data membesar? | **Tidak di satu laptop.** Rasio turun 8,0× → 3,3× (×1 → ×6), tapi biaya per tambahan data Spark tetap ±2× pandas |
| Kapan Spark lebih unggul? | Saat data **tidak muat di memori** satu mesin, atau saat bisa ditambah mesin (cluster). Memori Spark tertahan ±4,7 GB, sedangkan pandas tumbuh linear |
| Engine default? | **pandas** (`python main.py`). Spark tersedia lewat `python main.py --engine spark` |

## 2. Lingkungan & metodologi

| | |
|---|---|
| Mesin | Laptop Windows 11 Pro, Intel Core Ultra 5 235U (14 logical core), RAM 15,5 GB |
| Software | Python 3.14.7, pandas 3.0.6, PySpark 4.2.0 (`local[*]`, driver 4 GB), OpenJDK 25.0.4, PostgreSQL lokal |
| Data | Olist ×1 = 1,55 juta baris raw. ×3 dan ×6 dibuat dengan `benchmark.scale_data` (ID baru per salinan, relasi tetap utuh) |
| Skenario | **e2e**: pipeline lengkap persis `main.py` (CSV + API → PostgreSQL), 3 run per engine, ditampilkan median. **compute**: extract + transform + summary tanpa DB/internet, ×1 (2 run), ×3 dan ×6 (1 run) |
| Isolasi | Setiap run = proses baru (tanpa cache/JVM sisa). Engine dijalankan bergantian agar kondisi mesin tidak menguntungkan satu pihak |
| Memori | Sampel RSS setiap 0,2 detik untuk proses Python **dan** proses JVM anaknya. Data Spark tinggal di JVM; mengukur Python saja membuat Spark tampak hemat secara keliru |

Hasil Spark lebih bervariasi daripada pandas: total e2e 177,6–212,2 detik (pandas 64,5–70,0), compute ×1
98,2–165,7 detik (pandas 15,7–17,4). Karena itu dipakai median, dan kesimpulan tidak bergantung pada satu run.

## 3. Kebenaran dulu: apakah hasilnya sama?

Perbandingan kecepatan tidak ada artinya jika hasilnya berbeda. Kedua engine dijalankan pada dataset lengkap
dan 14 tabel dibandingkan sel per sel (`tests/equivalence.py`, `tests/test_spark_equivalence.py`).

| Tabel | Hasil | Sel berbeda (semua di dalam toleransi) | Penyebab |
|---|---|---:|---|
| category_translation, customers, sellers, products, exchange_rates, orders, order_items, order_payments, state_delivery_summary | **identik** | 0 | |
| geolocation (`lat`, `lng`) | toleransi | 3.814 & 2.383 dari 19.010 (maks 1,4·10⁻¹⁴) | median: pandas `(a+b)/2`, Spark `a + (b−a)·0,5`, beda di digit ke-15 |
| order_reviews (`response_hours`) | toleransi | 1.423 dari 99.154 (tepat 0,01) | pembulatan nilai `,xx5`: numpy *half-to-even* pada float, Spark *HALF_UP* |
| daily_sales, monthly_category_sales, seller_performance | toleransi | 1–35 per kolom (tepat 0,01 / 0,0001) | sama: kolom `ROUND(x, 2)` / `ROUND(x, 4)` |

Lapis verifikasi tambahan:
- **Log identik.** Jumlah baris terdampak per aturan dan 121 + 50 quality check sama persis di kedua engine.
- **28 anomali yang sama tertangkap** oleh quality check Spark (mutation test).
- **`sql/04_verify.sql` pada data yang dimuat Spark**: 0 pelanggaran, revenue R$ 15.735.527,03 (sama sampai sen dengan pandas), 0 baris berbeda dari perhitungan SQL murni.

## 4. Hasil end-to-end per modul (×1, median 3 run)

| Tahap | pandas (dtk) | Spark (dtk) | Spark / pandas |
|---|---:|---:|---:|
| Cek koneksi database | 0,2 | 0,3 | – |
| Start Spark session (JVM) | – | 14,8 | – |
| Extract (CSV + API) | 4,1 | 19,6 | 4,8× |
| Load raw | 7,0 | 33,3 | 4,8× |
| Transform + quality check clean | 12,3 | 71,6 | 5,8× |
| Load clean | 40,2 | **29,0** | **0,7×** |
| Summary + rekonsiliasi mart | 2,0 | 22,2 | 10,8× |
| Load mart | 0,4 | 3,6 | 9,4× |
| **TOTAL** | **65,8** | **196,1** | **3,0×** |

| Sumber daya | pandas | Spark |
|---|---:|---:|
| Memori puncak proses Python | 541 MB | 143 MB |
| Memori puncak JVM | – | 3.562 MB |
| **Memori puncak total** | **541 MB** | **3.687 MB** |
| Waktu CPU total | 61 dtk | 474 dtk (Python 34 + JVM 440) |
| Rata-rata core terpakai (CPU ÷ waktu) | 0,9 dari 14 | 2,4 dari 14 |

## 5. Analisis per modul

### 5.1 Session (khusus Spark): biaya tetap 14,8 detik
Menyalakan JVM, memuat ratusan kelas Spark, dan menyiapkan scheduler. pandas tidak punya biaya ini. Untuk job
batch yang berjalan sekali sehari tidak masalah; untuk job kecil yang sering, biaya ini mendominasi.

### 5.2 Extract: pandas 4,1 dtk vs Spark 19,6 dtk
| Variabel | pandas | Spark |
|---|---|---|
| Parser | C parser `read_csv` | Univocity (JVM) |
| Paralelisme | 1 thread | Seharusnya per partisi, tapi `multiLine=True` membuat **1 file = 1 partisi** (tidak bisa dipecah) |
| Biaya tambahan | – | `cache()` + `count()` per file = 9 job; kolom `_row_id` agar urutan baris deterministik |
| Jebakan | BOM, zip `01037` → `dtype=str` | Opsi default membaca **104.162** baris review (seharusnya 99.224) tanpa error |

`multiLine=True` wajib untuk kebenaran (komentar review berisi baris baru), tapi mengorbankan keunggulan utama
Spark: membaca satu file besar secara paralel.

### 5.3 Transform + quality clean: pandas 12,3 dtk vs Spark 71,6 dtk
| Variabel | pandas | Spark |
|---|---|---|
| Model eksekusi | Eager: setiap baris kode langsung dieksekusi di memori | Lazy: rencana kueri dibangun dulu, dieksekusi saat ada *action* |
| Hitung baris per aturan | `mask.sum()` gratis | Setiap `count()` = 1 job. Solusi: `RuleSet` menghitung semua aturan dalam 1 agregasi per tabel |
| Jumlah action Spark | – | ±40 (perkiraan dari kode; versi awal beberapa kali lipat lebih banyak) |
| Overhead per job | – | ±0,6 dtk tetap di mesin ini, bahkan untuk 10 baris (§7.3) |
| Join antar tabel | `isin` / `map` dengan hash di memori | Shuffle atau broadcast join (AQE) |
| Presisi uang | float64 | `DecimalType` (eksak) |
| Ukuran kode | 334 baris logis | 400 baris logis |

Riwayat optimasi Spark (semuanya ditemukan lewat profiling, bukan tebakan):

| Masalah | Gejala | Perbaikan | Dampak |
|---|---|---|---|
| Flag aturan saling mereferensi | `OutOfMemoryError` saat menyusun rencana, untuk **5 baris** | Flag independen, status hidup dihitung setelah checkpoint | Bisa jalan |
| Lineage panjang | `count()` 2 baris butuh 10 dtk, lalu OOM | `localCheckpoint()` per tabel | Bisa jalan |
| `createDataFrame(list)` | 3 baris = ±55 dtk (14 proses `python.exe` di Windows) | Arrow / fungsi native | ±−100 dtk |
| `count()` berulang & quality ±40 job | ±0,6 dtk × ratusan job | `rows.py`, quality 1 agregasi per tabel, duplikat via `groupBy` | 255,6 → 65,9 dtk |

### 5.4 Summary + rekonsiliasi mart: pandas 2,0 dtk vs Spark 22,2 dtk (10,8×)
Data mart kecil (4.976 baris dari 570 ribu). Pekerjaan sebenarnya hanya beberapa `groupBy`, sehingga hampir
seluruh waktu Spark adalah overhead job (±14 action: agregasi, checkpoint 4 tabel, 10 job quality).
Rasio terburuk ada di sini karena porsi komputasi paling kecil dibanding porsi overhead.

### 5.5 Load raw: pandas 7,0 dtk vs Spark 33,3 dtk
| Variabel | pandas | Spark |
|---|---|---|
| Mekanisme | `COPY FROM STDIN` (psycopg), satu stream | JDBC batch `INSERT` paralel → staging → `INSERT ... SELECT` |
| Data ditulis | 1× | 2× (staging + target) |
| Atomik | Ya, satu transaksi | Ya, tapi hanya karena pola staging (Spark JDBC sendiri tidak atomik) |

`COPY` adalah jalur tercepat ke PostgreSQL. Spark tidak punya `COPY` bawaan; JDBC `INSERT`, walaupun sudah
`reWriteBatchedInserts=true`, tetap kalah, ditambah biaya tulis dua kali.

### 5.6 Load clean: pandas 40,2 dtk vs Spark 29,0 dtk (satu-satunya kemenangan Spark)
Di sini pandas memakai `to_sql` (INSERT lewat SQLAlchemy, satu koneksi), bukan `COPY`, karena tipe datanya
beragam (tanggal, angka, boolean). Spark menulis dengan 4 koneksi paralel. Kemenangan ini menunjukkan
**bottleneck yang sebenarnya ada di cara menulis ke database, bukan di engine**: mengganti `to_sql` di engine
pandas dengan `COPY` (seperti di Load raw) kemungkinan besar membalik hasil ini (lihat §8).

### 5.7 Load mart: pandas 0,4 dtk vs Spark 3,6 dtk
4.976 baris. Biaya Spark = 4 job tulis JDBC + `CREATE`/`DROP` tabel staging.

### 5.8 Variabel non-performa

| Variabel | pandas | Spark |
|---|---|---|
| Dependensi tambahan | – | Java 17+, PySpark (±400 MB), pyarrow, driver JDBC, schema `staging` |
| Kompatibilitas Windows | Langsung jalan | Butuh penanganan khusus: tanpa `winutils.exe`, tanpa Python worker |
| Kompatibilitas versi | pandas 3 resmi | PySpark 4.2 **belum resmi mendukung pandas 3** (peringatan resmi), dimitigasi test ekuivalensi |
| Determinisme | Urutan baris bawaan | Harus dibuat eksplisit (`_row_id`) |
| Logika NULL | NaN pada float: perbandingan = False | Tiga nilai (NULL); semua kondisi dibungkus `_true()` |
| Debugging | Error muncul di baris penyebabnya | Error muncul saat *action*, jauh dari baris penyebabnya; stack trace JVM panjang |
| Waktu test | 84 test ±25 dtk | 43 test Spark ±7,5 menit |
| Ukuran kode total | 796 baris logis | 888 baris logis (+12%) |
| Batas skala | RAM satu mesin | Disk (spill) dan jumlah mesin (cluster) |

## 6. Skalabilitas (extract + transform + summary, tanpa DB)

| Skala | Baris raw | pandas | Spark | Spark / pandas | Memori pandas | Memori Spark (Python + JVM) | CPU pandas | CPU Spark |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ×1 | 1.551.481 | 16,5 dtk | 131,9 dtk | 8,0× | 495 MB | 3.324 MB | 19 dtk | 479 dtk |
| ×3 | 4.653.183 | 36,8 dtk | 184,8 dtk | 5,0× | 1.212 MB | 4.156 MB | 37 dtk | 639 dtk |
| ×6 | 9.305.736 | 91,9 dtk | 299,7 dtk | 3,3× | 2.298 MB | 4.750 MB | 93 dtk | 1.082 dtk |

Rincian per tahap ×6: extract 23,6 vs 54,0 dtk (2,3×); transform 51,4 vs 167,4 dtk (3,3×); summary 16,0 vs 60,0 dtk (3,7×).

**Cara membaca tabel ini dengan benar:**

1. **Rasio turun karena biaya tetap Spark tersebar, bukan karena Spark menyusul.** Biaya marginal dari ×3 ke ×6
   adalah +55 dtk untuk pandas dan +115 dtk untuk Spark: setiap tambahan data, Spark butuh ±2× waktu pandas.
   Jika tren ini berlanjut, rasionya mendekati ±2×, bukan di bawah 1×.
2. **Memori adalah titik baliknya.** pandas tumbuh ±360 MB per ×1 data dan seluruh data harus muat di RAM.
   Spark tertahan ±4,7 GB karena heap dibatasi 4 GB dan sisanya di-*spill* ke disk. *Ekstrapolasi (belum diukur):*
   dengan RAM 15,5 GB, pandas akan kehabisan memori di sekitar ×30–35 (±50 juta baris raw); Spark tetap bisa
   berjalan, hanya lebih lambat.
3. **CPU: Spark memakai 11–26× lebih banyak waktu CPU** dan rata-rata hanya 2,4–3,6 dari 14 core. Di cloud yang
   ditagih per core-jam, ini berarti biaya lebih tinggi untuk hasil yang lebih lambat pada ukuran data ini.
4. **Ini satu laptop.** Keunggulan utama Spark, yaitu menambah mesin (*scale out*), tidak bisa diuji di sini.

## 7. Temuan teknis selama refactor

### 7.1 Bug & jebakan yang ditemukan
| Temuan | Dampak jika tidak ditemukan |
|---|---|
| Spark CSV tanpa `multiLine`/`escape` membaca 4.938 baris review ekstra | Data rusak tanpa error |
| `pyarrow` (wajib untuk Spark) membuat pandas 3 memakai string Arrow; `Series.isin` jadi **75× lebih lambat** (2,6 dtk vs 34 ms per 100 ribu ID) dan engine pandas **2× lebih lambat** | Engine pandas melambat diam-diam setelah dependensi baru dipasang. Dikunci ke backend `python` di `olist_pipeline/config.py` (hasil identik di 14 tabel) |
| **Bug laten di engine pandas**: `~(NA >= 1)` pada kolom `Int64` = NA, sehingga nilai kosong lolos aturan "tidak valid" | Pipeline berhenti di quality check, padahal kasusnya bisa ditangani. Ditemukan karena porting ke Spark memaksa setiap kondisi ditulis dengan logika tiga nilai |
| Spark `SUM` atas tabel kosong = NULL (pandas: 0) | Validator crash alih-alih melaporkan kegagalan rekonsiliasi |
| Spark JDBC `mode("overwrite")` men-DROP tabel target | PK/FK/CHECK buatan DDL hilang |

### 7.2 Windows
- `spark.jars.packages` memanggil `chmod` Hadoop yang butuh `winutils.exe` (biner pihak ketiga). Driver JDBC
  dipasang langsung di classpath, diunduh dari Maven Central dan diverifikasi SHA-256.
- Proses worker Python tidak bisa di-fork/dipakai ulang, sehingga setiap Python UDF/RDD memicu `python.exe` baru
  per partisi. Engine ini sengaja tidak memakai Python UDF sama sekali.
- Saat shutdown, Spark mencetak `ERROR: The process ... could not be terminated`. Pesan ini kosmetik dan tidak
  memengaruhi hasil maupun exit code.

### 7.3 Overhead ±0,6 detik per job (hipotesis: Java 25)
`spark.range(10).count()` butuh ±600 ms, sementara eksekusi task-nya sendiri hanya 81 ms dan perencanaannya 13 ms.
Overhead ada di lapisan pelacakan eksekusi Spark SQL (`SQLExecution`). Spark 4.x resmi diuji dengan Java 17/21,
sedangkan mesin ini memakai **Java 25**. *Hipotesis ini belum diuji* (menjalankan JDK lain di sesi ini tidak
diizinkan). Cara mengujinya: pasang Temurin JDK 21, set `JAVA_HOME`, lalu jalankan ulang
`python -m benchmark.run --mode compute --repeat 2 --out benchmark/results/compute_x1_jdk21.json`.
Dengan ±40 job, perbaikan overhead ini bisa memangkas ±20 detik dari run Spark, tapi tidak mengubah kesimpulan.

## 8. Rekomendasi

| Situasi | Pilihan |
|---|---|
| Dataset ini (±1,5 juta baris, < 1 GB di memori), satu mesin | **pandas** (default) |
| Data tumbuh sampai mendekati ±⅓ RAM mesin | Optimasi pandas dulu: `COPY` untuk load clean, tipe data yang lebih hemat, proses per tabel/per chunk |
| Data melebihi RAM satu mesin, atau tersedia cluster (Databricks, EMR, Dataproc) | **Spark**. Kode `spark_engine/` bisa dipakai dengan mengganti `SPARK_MASTER` dan tujuan load |
| Banyak job kecil yang sering | pandas (biaya tetap Spark ±15 dtk + ±0,6 dtk per job) |

Pelajaran terpenting: **"Spark lebih cepat untuk big data" hanya benar jika datanya benar-benar besar dan ada
lebih dari satu mesin.** Untuk data yang muat di memori, overhead terdistribusi (JVM, penjadwalan job, shuffle,
serialisasi) lebih mahal daripada pekerjaannya sendiri. Keputusan memakai Spark seharusnya didasarkan pada ukuran
data dan infrastruktur, dan dibuktikan dengan pengukuran seperti ini.

Peluang perbaikan yang belum dikerjakan:
- Engine pandas: ganti `to_sql` dengan `COPY` di load clean/mart (tahap terlama pandas, 40,2 dtk).
- Engine Spark: uji JDK 21 (§7.3); tanpa `multiLine` untuk file yang terbukti tidak berisi baris baru
  (semua file kecuali review), agar bisa dibaca paralel.

## 9. Cara mengulang benchmark

```powershell
# End-to-end (memakai database & internet), 3 run per engine
python -m benchmark.run --mode e2e --repeat 3 --out benchmark/results/e2e_x1.json

# Skalabilitas (tanpa database & internet)
python -m benchmark.scale_data --factor 3 --out benchmark/data_x3
python -m benchmark.scale_data --factor 6 --out benchmark/data_x6
python -m benchmark.run --mode compute --repeat 2 --out benchmark/results/compute_x1.json
python -m benchmark.run --mode compute --data-dir benchmark/data_x3 --repeat 1 --out benchmark/results/compute_x3.json
python -m benchmark.run --mode compute --data-dir benchmark/data_x6 --repeat 1 --out benchmark/results/compute_x6.json

# Tabel ringkasan dari file hasil
python -m benchmark.report
```

Benchmark e2e memakai database dengan pola full refresh yang sama seperti pipeline biasa; setelah selesai,
isi database sama dengan hasil run pipeline normal.
