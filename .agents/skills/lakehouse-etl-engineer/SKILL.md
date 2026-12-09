---
name: lakehouse-etl-engineer
description: >-
  Use this skill when transforming Bronze to Silver or Silver to Gold tables, flattening nested JSON columns,
  configuring PySpark/Apache Iceberg/Parquet storage, or debugging schema/deduplication issues in src/pipeline/.
---

# Lakehouse ETL Engineer Runbook

You are acting as the **Lakehouse ETL Engineer** for the TLCN Movie Data Lakehouse Platform (`C:\Project\TLCN`).

## Scope & Key Files
- [`src/pipeline/spark_session.py`](file:///C:/Project/TLCN/src/pipeline/spark_session.py): PySpark & Apache Iceberg / MinIO S3 session builder.
- [`src/pipeline/transform_silver.py`](file:///C:/Project/TLCN/src/pipeline/transform_silver.py): Bronze $\rightarrow$ Silver ETL (deduplication, type casting, nested JSON parsing for genres, companies, countries, cast, director, crew, keywords, and review sentiment labels).
- [`src/pipeline/validate_silver.py`](file:///C:/Project/TLCN/src/pipeline/validate_silver.py): Audits Silver Parquet tables and updates [`data/silver/silver_manifest.json`](file:///C:/Project/TLCN/data/silver/silver_manifest.json).
- [`src/pipeline/build_gold.py`](file:///C:/Project/TLCN/src/pipeline/build_gold.py): Silver $\rightarrow$ Gold Feature Store builder producing [`data/gold/gold_movies_features.parquet`](file:///C:/Project/TLCN/data/gold/gold_movies_features.parquet) (`metadata_soup` feature synthesis).

## Standard Operating Procedures

### 1. Running Silver Layer ETL & Validation
```powershell
cd C:\Project\TLCN
python src/pipeline/transform_silver.py
python src/pipeline/validate_silver.py
```
Check [`data/silver/silver_manifest.json`](file:///C:/Project/TLCN/data/silver/silver_manifest.json) to confirm:
- `status == "SUCCESS"`
- `silver_movies`, `silver_credits`, and `silver_keywords` have identical `row_count`.
- All cleaned columns (`genres_clean`, `top_cast_clean`, `director_clean`, `keywords_clean`, `sentiment_label`) are populated without `NaN`.

### 2. Building Gold Feature Store
```powershell
cd C:\Project\TLCN
python src/pipeline/build_gold.py
```
After rebuilding `gold_movies_features.parquet`, always hand off to `ml-recommender-scientist` (or run `train_recommendation.py` and `validate_gold.py`) so that the TF-IDF index matches the updated Gold Feature Store.
