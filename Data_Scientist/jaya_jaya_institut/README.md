# Proyek Akhir: Menyelesaikan Permasalahan Perusahaan Edutech

## Business Understanding
Jaya Jaya Institut merupakan institusi pendidikan perguruan tinggi yang telah berdiri sejak tahun 2000 dan telah mencetak banyak lulusan dengan reputasi yang sangat baik. Akan tetapi, terdapat banyak juga mahasiswa yang tidak menyelesaikan pendidikannya alias *dropout*. Jumlah dropout yang tinggi merupakan masalah besar bagi institusi pendidikan karena berdampak pada reputasi, pendapatan, dan efektivitas proses pembelajaran. Oleh karena itu, Jaya Jaya Institut ingin mendeteksi sedini mungkin mahasiswa yang berpotensi dropout agar dapat segera diberi bimbingan khusus.

### Permasalahan Bisnis
1. Tingkat dropout mahasiswa Jaya Jaya Institut tinggi: 1.421 dari 4.424 mahasiswa (32,1%) dropout.
2. Jaya Jaya Institut belum mengetahui faktor-faktor apa saja yang paling berkaitan dengan mahasiswa dropout.
3. Jaya Jaya Institut belum memiliki dashboard untuk memahami data dan memonitor performa mahasiswa.
4. Jaya Jaya Institut belum memiliki sistem untuk mendeteksi lebih awal mahasiswa yang berpotensi dropout.

### Cakupan Proyek
1. Memahami dan menyiapkan data performa mahasiswa (data understanding dan data preparation).
2. Menganalisis faktor-faktor yang berkaitan dengan dropout melalui exploratory data analysis.
3. Membuat business dashboard di Metabase untuk memonitor performa mahasiswa dan faktor-faktor penyebab dropout.
4. Membangun model machine learning untuk memprediksi mahasiswa yang berpotensi dropout.
5. Membuat prototype sistem machine learning menggunakan Streamlit dan men-deploy-nya ke Streamlit Community Cloud.
6. Menyusun kesimpulan dan rekomendasi action items untuk Jaya Jaya Institut.

### Persiapan

Sumber data: [Students' Performance – Jaya Jaya Institut](https://github.com/dicodingacademy/dicoding_dataset/tree/main/students_performance) (`data.csv`, 4.424 mahasiswa, 37 kolom, pemisah `;`).

Setup environment:
```
py -3.11 -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python -m pip install jupyter
```

Menjalankan notebook (data dashboard dikirim ke database PostgreSQL/Supabase melalui environment variable `DATABASE_URL`; di PowerShell):
```
$env:DATABASE_URL = 'postgresql://postgres.<project-ref>:<PASSWORD>@aws-1-ap-southeast-1.pooler.supabase.com:5432/postgres'
jupyter notebook
```

Menjalankan Metabase beserta dashboard yang telah dibuat:
```
docker run -d -p 3000:3000 --name metabase metabase/metabase
docker cp metabase.db.mv.db metabase:/metabase.db/metabase.db.mv.db
docker restart metabase
```
Setelah itu buka `http://localhost:3000`.

## Business Dashboard
Dashboard **Student Performance Dashboard – Jaya Jaya Institut** dibuat menggunakan Metabase dan dapat diakses secara lokal menggunakan berkas `metabase.db.mv.db`.

- Email: `root@mail.com`
- Password: `root123`

Dashboard membantu Jaya Jaya Institut menjawab tiga pertanyaan dengan cepat: **seberapa tinggi tingkat dropout**, **program studi mana yang paling terdampak**, dan **faktor apa yang menyebabkannya**. Seluruh chart faktor menampilkan **dropout rate (%)**, yaitu persentase mahasiswa dropout pada setiap kelompok, sehingga kelompok dengan nilai di atas rata-rata (32,1%) langsung terlihat sebagai kelompok berisiko. Dashboard dilengkapi filter **Program Studi**, **Gender**, dan **Kelompok Usia** sehingga seluruh chart dapat difokuskan pada kelompok tertentu, serta fitur klik (*drill-down*) pada chart untuk melihat detail data mahasiswa.

Isi dashboard dikelompokkan sebagai berikut:
1. **Ringkasan**: total mahasiswa (4.424), mahasiswa dropout (1.421), dropout rate (32,1%), dan mahasiswa yang masih aktif (794).
2. **Program Studi**: dropout rate per program studi, diurutkan dari yang tertinggi.
3. **Faktor Akademik**: dropout rate berdasarkan jumlah unit kuliah yang lulus dan nilai rata-rata pada semester 1 dan semester 2.
4. **Faktor Finansial & Demografi**: dropout rate berdasarkan status pelunasan biaya kuliah, tunggakan, beasiswa, kelompok usia saat mendaftar, waktu kuliah, dan gender.

Hal yang paling menonjol pada dashboard:

| Faktor | Kelompok paling berisiko | Dropout rate | Pembanding |
| --- | --- | --- | --- |
| Unit kuliah lulus semester 2 | 0 unit | 83,6% | 7 unit atau lebih: 8,2% |
| Unit kuliah lulus semester 1 | 0 unit | 79,4% | 7 unit atau lebih: 10,6% |
| Nilai rata-rata semester 2 | Tanpa nilai (0) | 83,6% | 14–20: 10,3% |
| Biaya kuliah lunas | Tidak | 86,6% | Ya: 24,7% |
| Memiliki tunggakan | Ya | 62,0% | Tidak: 28,3% |
| Penerima beasiswa | Tidak | 38,7% | Ya: 12,2% |
| Kelompok usia saat mendaftar | 26–30 tahun | 59,8% | 17–20 tahun: 21,2% |
| Program studi | Biofuel Production Technologies, Equinculture, Informatics Engineering | 66,7%, 55,3%, 54,1% | Nursing: 15,4% |
| Waktu kuliah | Malam | 42,9% | Siang: 30,8% |
| Gender | Laki-laki | 45,1% | Perempuan: 25,1% |

## Menjalankan Sistem Machine Learning
Solusi machine learning yang dibuat adalah **sistem peringatan dini dropout** berbasis model **Logistic Regression**. Model dilatih pada 3.630 mahasiswa yang statusnya sudah final (Dropout atau Graduate) menggunakan 10 fitur yang paling berkaitan dengan dropout dan mudah diisi oleh pihak akademik: program studi, usia saat mendaftar, status beasiswa, status pelunasan biaya kuliah, tunggakan, jumlah unit kuliah lulus dan nilai rata-rata semester 1, serta jumlah unit kuliah diambil, unit lulus, dan nilai rata-rata semester 2. Fitur gender sengaja tidak digunakan agar prediksi tidak didasarkan pada jenis kelamin. Logistic Regression dipilih setelah dibandingkan dengan Random Forest dan Gradient Boosting karena memiliki CV F1, recall, dan ROC-AUC tertinggi. Pada data uji, model mendeteksi 94% mahasiswa yang benar-benar dropout (recall 0,94) dengan precision 0,87 dan ROC-AUC 0,98. Model disimpan pada `model/model.joblib`.

Prototype dibuat menggunakan Streamlit (`app.py`). Pengguna cukup mengisi data mahasiswa pada form, lalu menekan tombol **Prediksi**. Aplikasi menampilkan peluang dropout, kategori risiko (rendah < 30%, sedang 30–50%, tinggi ≥ 50%), dan hal-hal yang perlu diperhatikan untuk tindak lanjut.

Cara menjalankan prototype secara lokal (setelah setup environment):
```
python -m streamlit run app.py
```
Aplikasi akan terbuka di `http://localhost:8501`.

Link prototype di Streamlit Community Cloud: https://jaya-jaya-institut-dropout-data-science.streamlit.app/

## Conclusion
Dropout rate Jaya Jaya Institut mencapai **32,1%** (1.421 dari 4.424 mahasiswa). Berdasarkan analisis data, dashboard, dan model machine learning, faktor-faktor yang paling berkaitan dengan dropout adalah:

1. **Performa akademik semester awal**: mahasiswa yang tidak lulus satu pun unit kuliah di semester 2 memiliki dropout rate 83,6% dan di semester 1 79,4%, jauh di atas mahasiswa yang lulus 7 unit atau lebih (8,2% dan 10,6%). Jumlah unit lulus semester 2 juga merupakan fitur paling berpengaruh pada model.
2. **Kondisi finansial**: mahasiswa yang biaya kuliahnya belum lunas memiliki dropout rate 86,6% dan mahasiswa yang memiliki tunggakan 62,0%, sedangkan penerima beasiswa hanya 12,2%.
3. **Usia saat mendaftar**: mahasiswa yang mendaftar pada usia 26 tahun ke atas memiliki dropout rate sekitar 51–60%, 2,4–2,8 kali lipat mahasiswa usia 17–20 tahun (21,2%).
4. **Program studi**: dropout rate tertinggi terdapat pada Biofuel Production Technologies (66,7%), Equinculture (55,3%), Informatics Engineering (54,1%), dan Management kelas malam (50,7%), sedangkan Nursing paling rendah (15,4%).
5. **Waktu kuliah dan gender**: mahasiswa kelas malam (42,9%) dan laki-laki (45,1%) lebih banyak dropout dibanding kelas siang (30,8%) dan perempuan (25,1%).

Model Logistic Regression yang dibangun mampu mendeteksi 94% mahasiswa yang dropout dan menandai **434 dari 794 mahasiswa yang masih aktif (54,7%) sebagai berisiko tinggi dropout**, sehingga Jaya Jaya Institut dapat langsung memprioritaskan bimbingan untuk mahasiswa tersebut.

### Rekomendasi Action Items
Berikut rekomendasi action items yang dapat dilakukan Jaya Jaya Institut untuk menurunkan tingkat dropout:
- Menggunakan prototype prediksi dropout setiap akhir semester untuk mengidentifikasi mahasiswa berisiko tinggi, dimulai dari 434 mahasiswa aktif yang saat ini terdeteksi berisiko tinggi, lalu menugaskan dosen wali untuk melakukan bimbingan personal.
- Menjalankan program pendampingan akademik (tutor sebaya, kelas remedial, dan konsultasi dosen wali) bagi mahasiswa yang lulus kurang dari separuh unit kuliahnya pada semester 1, karena performa semester awal adalah sinyal dropout terkuat.
- Menyediakan skema keringanan biaya, seperti cicilan, penundaan pembayaran, dan konsultasi keuangan, bagi mahasiswa yang biaya kuliahnya belum lunas atau memiliki tunggakan.
- Memperluas program beasiswa dan bantuan finansial, terutama untuk mahasiswa berprestasi yang memiliki kendala ekonomi.
- Menyediakan dukungan khusus bagi mahasiswa yang mendaftar pada usia lebih dari 25 tahun dan mahasiswa kelas malam, misalnya jadwal yang lebih fleksibel, kelas daring, dan layanan konseling.
- Mengevaluasi kurikulum dan beban studi pada program studi dengan dropout rate tertinggi (Biofuel Production Technologies, Equinculture, Informatics Engineering, dan Management kelas malam).
- Memonitor dashboard secara berkala untuk melihat apakah dropout rate pada kelompok berisiko mulai menurun setelah action items dijalankan.
