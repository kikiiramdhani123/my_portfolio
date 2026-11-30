import argparse

import joblib
import pandas as pd

MODEL_PATH = "model/model.joblib"


def predict(input_path, output_path):
    model = joblib.load(MODEL_PATH)
    data = pd.read_csv(input_path)

    features = list(model.feature_names_in_)
    missing = [col for col in features if col not in data.columns]
    if missing:
        raise ValueError(f"Kolom berikut tidak ditemukan pada data input: {missing}")

    X = data[features]
    result = pd.DataFrame()
    if "EmployeeId" in data.columns:
        result["EmployeeId"] = data["EmployeeId"]
    result["attrition_probability"] = model.predict_proba(X)[:, 1].round(4)
    result["attrition_prediction"] = model.predict(X)
    result["attrition_status"] = result["attrition_prediction"].map({0: "Bertahan", 1: "Keluar"})

    result.to_csv(output_path, index=False)

    print(f"Jumlah karyawan diprediksi : {len(result)}")
    print(f"Diprediksi keluar          : {result['attrition_prediction'].sum()}")
    print(f"Hasil prediksi disimpan ke : {output_path}")
    print()
    print(result.head(10).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Prediksi attrition karyawan Jaya Jaya Maju")
    parser.add_argument("--input", required=True, help="Path file CSV data karyawan")
    parser.add_argument("--output", default="prediction_result.csv", help="Path file CSV hasil prediksi")
    args = parser.parse_args()

    predict(args.input, args.output)
