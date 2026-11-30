from pathlib import Path

import joblib
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Prediksi Dropout Mahasiswa - Jaya Jaya Institut", page_icon="🎓", layout="wide")

MODEL_PATH = Path(__file__).parent / "model" / "model.joblib"

COURSES = {
    "Advertising and Marketing Management": 9670,
    "Agronomy": 9003,
    "Animation and Multimedia Design": 171,
    "Basic Education": 9853,
    "Biofuel Production Technologies": 33,
    "Communication Design": 9070,
    "Equinculture": 9130,
    "Informatics Engineering": 9119,
    "Journalism and Communication": 9773,
    "Management": 9147,
    "Management (evening)": 9991,
    "Nursing": 9500,
    "Oral Hygiene": 9556,
    "Social Service": 9238,
    "Social Service (evening)": 8014,
    "Tourism": 9254,
    "Veterinary Nursing": 9085,
}
YES_NO = {"Ya": 1, "Tidak": 0}


@st.cache_resource
def load_model():
    return joblib.load(MODEL_PATH)


model = load_model()

with st.sidebar:
    st.header("Tentang aplikasi")
    st.write(
        "Prototype sistem peringatan dini untuk mendeteksi mahasiswa Jaya Jaya Institut "
        "yang berpotensi **dropout**, agar dapat segera diberi bimbingan khusus."
    )
    st.markdown(
        "**Model:** Logistic Regression  \n"
        "**Data latih:** 3.630 mahasiswa (Dropout & Graduate)  \n"
        "**Recall dropout:** 0,94  \n"
        "**ROC-AUC:** 0,98"
    )
    st.markdown(
        "**Cara membaca hasil**  \n"
        "🔴 Tinggi: peluang dropout ≥ 50%  \n"
        "🟠 Sedang: 30% – 50%  \n"
        "🟢 Rendah: < 30%"
    )

st.title("🎓 Prediksi Risiko Dropout Mahasiswa")
st.caption("Isi data mahasiswa di bawah ini, lalu klik **Prediksi** untuk melihat peluang mahasiswa tersebut dropout.")

with st.form("student_form"):
    st.subheader("1. Data mahasiswa")
    col1, col2 = st.columns(2)
    with col1:
        course = st.selectbox("Program studi", list(COURSES.keys()), index=list(COURSES).index("Management"))
    with col2:
        age = st.number_input("Usia saat mendaftar (tahun)", min_value=17, max_value=70, value=20, step=1)

    st.subheader("2. Kondisi finansial")
    col1, col2, col3 = st.columns(3)
    with col1:
        tuition = st.radio("Biaya kuliah sudah lunas?", ["Ya", "Tidak"], horizontal=True)
    with col2:
        debtor = st.radio("Memiliki tunggakan/utang?", ["Tidak", "Ya"], horizontal=True)
    with col3:
        scholarship = st.radio("Penerima beasiswa?", ["Tidak", "Ya"], horizontal=True)

    st.subheader("3. Performa akademik")
    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**Semester 1**")
        sem1_approved = st.number_input("Jumlah unit kuliah lulus", min_value=0, max_value=26, value=6, step=1,
                                        key="sem1_approved")
        sem1_grade = st.number_input("Nilai rata-rata (0-20)", min_value=0.0, max_value=20.0, value=13.0, step=0.1,
                                     key="sem1_grade", help="Isi 0 jika belum ada unit kuliah yang dinilai.")
    with col2:
        st.markdown("**Semester 2**")
        sem2_enrolled = st.number_input("Jumlah unit kuliah diambil", min_value=0, max_value=23, value=6, step=1,
                                        key="sem2_enrolled")
        sem2_approved = st.number_input("Jumlah unit kuliah lulus", min_value=0, max_value=23, value=6, step=1,
                                        key="sem2_approved")
        sem2_grade = st.number_input("Nilai rata-rata (0-20)", min_value=0.0, max_value=20.0, value=13.0, step=0.1,
                                     key="sem2_grade", help="Isi 0 jika belum ada unit kuliah yang dinilai.")

    submitted = st.form_submit_button("Prediksi", type="primary", use_container_width=True)

if submitted:
    if sem2_approved > sem2_enrolled:
        st.error("Jumlah unit kuliah lulus semester 2 tidak boleh lebih besar dari jumlah unit yang diambil.")
        st.stop()

    data = pd.DataFrame([{
        "Course": COURSES[course],
        "Age_at_enrollment": age,
        "Scholarship_holder": YES_NO[scholarship],
        "Tuition_fees_up_to_date": YES_NO[tuition],
        "Debtor": YES_NO[debtor],
        "Curricular_units_1st_sem_approved": sem1_approved,
        "Curricular_units_1st_sem_grade": sem1_grade,
        "Curricular_units_2nd_sem_enrolled": sem2_enrolled,
        "Curricular_units_2nd_sem_approved": sem2_approved,
        "Curricular_units_2nd_sem_grade": sem2_grade,
    }])[list(model.feature_names_in_)]

    probability = float(model.predict_proba(data)[0, 1])

    st.divider()
    st.subheader("Hasil prediksi")
    col1, col2 = st.columns([1, 2])
    with col1:
        st.metric("Peluang dropout", f"{probability:.1%}")
        st.progress(probability)
    with col2:
        if probability >= 0.5:
            st.error("🔴 **Risiko TINGGI dropout.** Prioritaskan mahasiswa ini untuk bimbingan khusus "
                     "dan pendampingan akademik secepatnya.")
        elif probability >= 0.3:
            st.warning("🟠 **Risiko SEDANG dropout.** Pantau perkembangan mahasiswa ini dan lakukan "
                       "konsultasi dengan dosen wali.")
        else:
            st.success("🟢 **Risiko RENDAH dropout.** Mahasiswa ini diperkirakan dapat melanjutkan studi; "
                       "tetap lakukan pemantauan rutin.")

    concerns = []
    if tuition == "Tidak":
        concerns.append("Biaya kuliah belum lunas: tawarkan skema cicilan atau konsultasi keuangan.")
    if debtor == "Ya":
        concerns.append("Memiliki tunggakan: hubungkan dengan bagian keuangan atau program bantuan.")
    if sem2_enrolled > 0 and sem2_approved < sem2_enrolled / 2:
        concerns.append("Kurang dari separuh unit kuliah semester 2 yang lulus: berikan tutor atau "
                        "pendampingan akademik.")
    if sem2_grade < 12:
        concerns.append("Nilai rata-rata semester 2 di bawah 12: evaluasi kesulitan belajar bersama dosen wali.")
    if concerns:
        st.markdown("**Hal yang perlu diperhatikan:**")
        for item in concerns:
            st.markdown(f"- {item}")

    with st.expander("Lihat data yang diprediksi"):
        st.dataframe(data, use_container_width=True, hide_index=True)
