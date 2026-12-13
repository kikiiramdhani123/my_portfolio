# Proyek Akhir: Menyelesaikan Permasalahan Human Resources (Attrition Karyawan)

## Business Understanding

Jaya Jaya Maju merupakan perusahaan multinasional yang telah berdiri sejak tahun 2000 dan memiliki lebih dari 1.000 karyawan yang tersebar di seluruh penjuru negeri. Walaupun telah menjadi perusahaan yang cukup besar, Jaya Jaya Maju masih kesulitan dalam mengelola karyawan. Hal ini berimbas pada tingginya *attrition rate* (rasio jumlah karyawan yang keluar dengan total karyawan keseluruhan) hingga lebih dari 10%.

Untuk mencegah kondisi ini semakin parah, manajer departemen HR ingin mengetahui faktor-faktor yang memengaruhi tingginya attrition rate serta membutuhkan business dashboard untuk memonitor faktor-faktor tersebut.

### Permasalahan Bisnis

1. Attrition rate perusahaan lebih dari 10%, sehingga perusahaan kehilangan banyak karyawan.
2. Departemen HR belum mengetahui faktor apa saja yang membuat karyawan keluar.
3. Departemen HR belum memiliki dashboard untuk memonitor attrition rate dan faktor-faktor yang memengaruhinya.
4. Departemen HR belum memiliki cara untuk mengidentifikasi lebih awal karyawan yang berisiko keluar.

### Cakupan Proyek

1. Memahami dan membersihkan data karyawan (data understanding dan data preparation).
2. Menganalisis faktor-faktor yang memengaruhi attrition rate melalui exploratory data analysis.
3. Membuat business dashboard di Metabase untuk memonitor attrition rate dan faktor-faktor yang memengaruhinya.
4. Membuat model machine learning untuk memprediksi karyawan yang berisiko keluar, beserta script Python untuk menjalankan prediksi.
5. Menyusun kesimpulan dan rekomendasi action items untuk departemen HR.

### Persiapan

Sumber data: [employee_data.csv](https://raw.githubusercontent.com/dicodingacademy/dicoding_dataset/main/employee/employee_data.csv) (Dicoding Academy). Dataset berisi 1.470 karyawan dengan 35 kolom; 412 karyawan belum memiliki status `Attrition` sehingga analisis dan pemodelan menggunakan 1.058 karyawan yang statusnya diketahui.

Setup environment (Python 3.9–3.11):

```
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Menjalankan notebook (data untuk dashboard dikirim ke database PostgreSQL/Supabase melalui environment variable `DATABASE_URL`):

```
set DATABASE_URL=postgresql://postgres.<project-ref>:<PASSWORD>@aws-1-ap-southeast-1.pooler.supabase.com:5432/postgres
jupyter notebook
```

Jika menggunakan PowerShell, ganti baris `set` dengan `$env:DATABASE_URL = 'postgresql://...'`.

Menjalankan Metabase beserta dashboard yang telah dibuat:

```
docker run -d -p 3000:3000 --name metabase metabase/metabase
docker cp metabase.db.mv.db metabase:/metabase.db/metabase.db.mv.db
docker restart metabase
```

Setelah itu buka `http://localhost:3000`.

## Business Dashboard

Dashboard **HR Attrition Dashboard – Jaya Jaya Maju** dibuat menggunakan Metabase dan dapat diakses secara lokal menggunakan berkas `metabase.db.mv.db`.

- Email: `root@mail.com`
- Password: `root123`

Di bagian paling atas terdapat ringkasan singkat berisi attrition rate perusahaan dan cara membaca chart. Dashboard membantu departemen HR melihat besarnya masalah attrition dan kelompok karyawan yang paling berisiko keluar. Seluruh chart menampilkan **attrition rate (%) per kelompok**, sehingga kelompok dengan nilai di atas rata-rata perusahaan (16,9%) langsung terlihat sebagai faktor risiko. Isi dashboard dikelompokkan sebagai berikut:

1. **Ringkasan**: total karyawan berstatus (1.058), karyawan keluar (179), karyawan bertahan (879), dan attrition rate (16,9%).
2. **Faktor Pekerjaan**: attrition rate berdasarkan lembur (OverTime), job role, job level, dan perjalanan dinas (business travel).
3. **Faktor Demografi & Kompensasi**: attrition rate berdasarkan kelompok usia, gaji bulanan, stock option level, masa kerja di perusahaan, total pengalaman kerja, dan status pernikahan.
4. **Faktor Kepuasan Kerja**: attrition rate berdasarkan tingkat environment satisfaction, job involvement, job satisfaction, dan work life balance (1 = terendah, 4 = tertinggi).

Hal yang paling menonjol pada dashboard:

| Faktor | Kelompok paling berisiko | Attrition rate | Pembanding |
| --- | --- | --- | --- |
| Lembur | OverTime = Yes | 31,9% | Tidak lembur 10,8% |
| Job role | Sales Representative | 43,1% | Research Director 3,2% |
| Job role | Laboratory Technician | 26,1% | Manager 6,3% |
| Total pengalaman kerja | 0–2 tahun | 42,9% | > 20 tahun 8,7% |
| Kelompok usia | 18–25 tahun | 38,0% | 36–40 tahun 10,6% |
| Masa kerja di perusahaan | 0–1 tahun | 34,6% | > 10 tahun 8,3% |
| Gaji bulanan | ≤ 2.500 | 32,9% | > 10.000 9,1% |
| Job level | Level 1 | 27,4% | Level 4 5,0% |
| Status pernikahan | Single | 26,7% | Divorced 9,5% |
| Stock option level | Level 0 | 25,7% | Level 2 7,3% |
| Perjalanan dinas | Travel_Frequently | 24,9% | Non-Travel 10,3% |
| Job involvement | Tingkat 1 (Low) | 40,0% | Tingkat 4 9,5% |
| Work life balance | Tingkat 1 (Bad) | 32,1% | Tingkat 3 14,7% |
| Environment satisfaction | Tingkat 1 (Low) | 27,3% | Tingkat 4 12,7% |

## Menjalankan Sistem Machine Learning

Model machine learning (Logistic Regression) disimpan pada `model/model.joblib`. Model menerima data karyawan dengan kolom yang sama seperti `employee_data.csv` dan menghasilkan peluang serta prediksi apakah karyawan akan keluar.

Cara menjalankan prediksi (dari folder proyek, setelah setup environment):

```
python prediction.py --input employee_data.csv --output prediction_result.csv
```

- `--input`: berkas CSV data karyawan yang akan diprediksi (kolom `Attrition` tidak diperlukan).
- `--output`: berkas CSV hasil prediksi (default `prediction_result.csv`) berisi `EmployeeId`, `attrition_probability`, `attrition_prediction` (1 = keluar, 0 = bertahan), dan `attrition_status`.

Pada data uji, model mampu mendeteksi 75% karyawan yang benar-benar keluar (recall kelas *Keluar* 0,75) dengan ROC-AUC 0,81, sehingga dapat digunakan HR sebagai sistem peringatan dini.

## Conclusion

Attrition rate Jaya Jaya Maju sebesar **16,9%** (179 dari 1.058 karyawan yang statusnya diketahui), jauh di atas batas 10%. Berdasarkan analisis data, dashboard, dan model machine learning, faktor-faktor yang paling memengaruhi tingginya attrition rate adalah:

1. **Lembur (OverTime)**: karyawan yang lembur memiliki attrition rate 31,9%, hampir tiga kali lipat karyawan yang tidak lembur (10,8%). Faktor ini juga menjadi salah satu peningkat risiko terbesar pada model.
2. **Karyawan muda dan baru**: attrition rate tertinggi ada pada karyawan dengan total pengalaman kerja 0–2 tahun (42,9%), usia 18–25 tahun (38,0%), dan masa kerja di perusahaan 0–1 tahun (34,6%).
3. **Posisi dan kompensasi rendah**: Sales Representative (43,1%), Laboratory Technician (26,1%), job level 1 (27,4%), gaji bulanan ≤ 2.500 (32,9%), dan tidak memiliki stock option (25,7%).
4. **Perjalanan dinas dan status pernikahan**: karyawan yang sering melakukan perjalanan dinas (24,9%) dan berstatus single (26,7%) lebih banyak keluar.
5. **Kepuasan dan keterlibatan kerja rendah**: karyawan dengan job involvement rendah (40,0%), work life balance buruk (32,1%), dan environment satisfaction rendah (27,3%) memiliki attrition rate jauh di atas rata-rata.

Sebaliknya, gender (16,2–17,4%) dan performance rating (16,8–17,6%) hampir tidak membedakan attrition rate, sedangkan perbedaan antardepartemen relatif kecil (15,3–20,7%).

### Rekomendasi Action Items (Optional)

Berikut rekomendasi action items yang dapat dilakukan perusahaan untuk menurunkan attrition rate hingga di bawah 10%:

- Membatasi dan memantau jam lembur, terutama pada Sales Representative dan Laboratory Technician, misalnya dengan menambah tenaga kerja atau rotasi shift, serta memberikan kompensasi lembur yang sepadan.
- Memperkuat program onboarding dan mentoring untuk karyawan dengan masa kerja di bawah 2 tahun, termasuk evaluasi rutin (check-in) pada 3, 6, dan 12 bulan pertama.
- Meninjau struktur gaji job level 1 dan karyawan bergaji ≤ 2.500, serta memperluas pemberian stock option sebagai insentif retensi jangka panjang.
- Menyusun jalur karier yang jelas bagi Sales Representative dan Laboratory Technician agar karyawan memiliki kesempatan naik ke job level yang lebih tinggi.
- Mengurangi frekuensi perjalanan dinas atau memberikan kompensasi tambahan dan waktu pemulihan bagi karyawan yang sering bepergian.
- Melakukan survei kepuasan karyawan secara berkala dan menindaklanjuti karyawan dengan skor job involvement, work life balance, atau environment satisfaction rendah.
- Menggunakan model machine learning (`prediction.py`) secara berkala untuk mengidentifikasi karyawan berisiko tinggi keluar, lalu melakukan pendekatan personal oleh atasan dan HR sebelum karyawan tersebut mengundurkan diri.
- Memonitor dashboard setiap bulan untuk melihat apakah attrition rate pada kelompok berisiko mulai turun setelah action items dijalankan.
