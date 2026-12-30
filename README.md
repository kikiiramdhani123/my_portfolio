# Rizky Ramdhani: Data Engineering Portfolio

Data pipelines, data analysis, machine learning and web applications. All data here is public or dummy data.

[LinkedIn](https://www.linkedin.com/in/rizky-ramdhani-302726364) · [kontaknyakiki@gmail.com](mailto:kontaknyakiki@gmail.com)

**Short on time?** Start with the [Indonesia Internet Speed Pipeline](https://github.com/kikiiramdhani123/indonesia-internet-speed-pipeline) and its [live dashboard](https://datastudio.google.com/reporting/a67bdbd6-e508-474e-879c-4d1ebc6e41cf), or try the [student dropout predictor](https://jaya-jaya-institut-dropout-data-science.streamlit.app/) in your browser.

## Data Engineering
### [Indonesia Internet Speed Pipeline](https://github.com/kikiiramdhani123/indonesia-internet-speed-pipeline)

Shows how fast the internet is in each of Indonesia's 514 regencies and cities, using open Speedtest data from Ookla. In a separate repository, with a [live dashboard](https://datastudio.google.com/reporting/a67bdbd6-e508-474e-879c-4d1ebc6e41cf) and [dbt docs](https://kikiiramdhani123.github.io/indonesia-internet-speed-pipeline/).

- **Scale:** 301 million raw rows from 31 quarters (2019–2026) → 9.2 million rows for Indonesia → a star schema in BigQuery
- **Quality:** 92 dbt tests, and GitHub Actions rebuilds one real quarter (10.1 million rows) on every push
- **Stack:** Python, DuckDB, dbt, Airflow, BigQuery, Docker, Data Studio

### [Olist Batch Pipeline](Data%20Engineer/batch_pipeline_project)

Turns raw files from a Brazilian online marketplace, plus exchange rates from an API, into tested reporting tables with one command. I wrote it twice, in pandas and in PySpark, to compare the two.

- **Scale:** 1.55 million raw rows → 570 thousand clean rows → 4,976 reporting rows, in about 62 seconds
- **Quality:** 171 data checks on every run and 127 automated tests
- **pandas vs PySpark:** both give the same results, apart from rounding of at most 0.01. On this data pandas was 3 times faster and used 7 times less memory ([benchmark](Data%20Engineer/batch_pipeline_project/docs/pandas_vs_pyspark.md))
- **Stack:** Python (pandas, PySpark), PostgreSQL, SQL, REST API, pytest

## Data Science

### [Student Dropout Prediction](Data_Scientist/jaya_jaya_institut)

Flags students at risk of dropping out, using 4,424 student records. [Open the live app](https://jaya-jaya-institut-dropout-data-science.streamlit.app/).

- **Result:** finds 94% of the students who drop out (recall 0.94), with precision 0.87 and ROC-AUC 0.98 on test data
- **Stack:** Python, scikit-learn, Streamlit

### [Employee Attrition Analysis](Data_Scientist/jaya_jaya_maju_attrition)

Looks at why employees leave, using 1,058 employee records with a 16.9% attrition rate. Includes an HR dashboard and a prediction model.

- **Result:** finds 75% of the employees who leave (recall 0.75), with ROC-AUC 0.81 on test data
- **Stack:** Python, scikit-learn, Metabase

## Data Analysis

- **[E-Commerce Data Analysis](https://github.com/kikiiramdhani123/proyek-analisis-data-ecommerce)** (separate repository): monthly sales trends, product categories, late deliveries and customer segments (RFM) in the Olist marketplace data. Python, Streamlit
- **[Looker Studio dashboards](Data%20Analyst/Google%20Looker)** (PDF): credit card and transaction reports

## Web Development

- **[POS Dimsum & Es Teh](Web%20Development/dimsumPOS)**: point-of-sale app covering sales, stock, recipes, purchasing and profit reports. A personal project, not yet used in a real shop. Next.js, TypeScript, PostgreSQL.
- **[Tallownara](Web%20Development/Tallownara)**: skincare landing page in English and Indonesian, with an admin panel for products and reviews. React, Flask, PostgreSQL.
- **[Web Profile](Web%20Development/Web%20Profile)**: an earlier version of my personal website. Next.js.

## Certificates

Certificates in SQL, Python, Azure, Power BI, Looker Studio and English are in [e-Certificate](e-Certificate).

---

Most project READMEs are written in Indonesian.
