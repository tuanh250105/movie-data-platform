# TLCN Engineering Organization & Multi-Agent Governance (`AGENTS.md`)

Welcome to the **Movie and TV Show Data Lakehouse Platform** (`C:\Project\TLCN`).
This repository operates under an enterprise multi-agent engineering workflow. Every agent working in this repository must adhere to the architecture, data contracts, SLAs, and handoff protocols defined below.

---

## 1. Multi-Agent Team Structure & Ownership

> **MANDATORY SUBAGENT DELEGATION POLICY**: Whenever a user request targets one or more tiers below (for review, architecture analysis, debugging, refactoring, or auditing), the Main Agent **MUST** invoke the corresponding specialized subagent(s) via `invoke_subagent` rather than executing the entire task inline.

| Agent ID / Skill | Role Title | Primary Ownership (`C:\Project\TLCN`) | Core Responsibilities |
| :--- | :--- | :--- | :--- |
| `data-ingestion-engineer` | **Data Ingestion Engineer** | `src/ingestion/`, `data/raw/` | TMDb REST API client, multi-task crawler, 4-layer quality filtering, Fair-Share scheduling, On-Demand Fast/Slow-Path ingestion, and `bronze_manifest.json` auditing. |
| `lakehouse-etl-engineer` | **Lakehouse ETL Engineer** | `src/pipeline/`, `data/silver/`, `data/gold/` | Medallion ETL transformations (Bronze $\rightarrow$ Silver $\rightarrow$ Gold), JSON flattening, schema enforcement, 100% deduplication, Snappy Parquet serialization, PySpark/Iceberg integration, and `Metadata Soup` feature engineering. |
| `ml-recommender-scientist` | **ML & Recommender Scientist** | `src/models/`, `models/` | Content-Based Recommender (TF-IDF 20,000 terms + SciPy CSR Cosine Matrix) and Sentiment Analysis Classifier (TF-IDF + Balanced Logistic Regression). Enforces latency and accuracy SLAs. |
| `serving-mlops-engineer` | **Serving & MLOps Engineer** | `src/serving/`, `Dockerfile`, `docker-compose.yml` | Flask REST API (`/api/health`, `/api/search`, `/api/recommend/<id>`, `/api/sentiment`), warmup inference, Fast-Path rate limiting, and Docker production deployment. |
| `qa-thesis-auditor` | **QA & Thesis Documentation Auditor** | `docs/`, `README.md`, `*/manifest.json` | End-to-end pipeline verification, cross-layer manifest reconciliation, and ensuring 100% numeric consistency between JSON manifests and thesis reports (`README.md`, `docs/*.md`, `docs/*.docx`). |

---

## 2. Medallion Lakehouse Data Contracts & Invariants

1. **Primary Key & Referential Integrity**:
   - All movie tables across Bronze (`movies_metadata`, `credits`, `keywords`) and Silver (`silver_movies`, `silver_credits`, `silver_keywords`) and Gold (`gold_movies_features`) must maintain **exact 1:1 row count parity** and **0 duplicate `id` values**.
2. **Storage Format Standards**:
   - **Bronze (`data/raw/`)**: Raw CSV + Parquet snapshots + `bronze_manifest.json`.
   - **Silver (`data/silver/`)**: Cleaned Snappy-compressed Parquet + CSV exports + `silver_manifest.json`.
   - **Gold (`data/gold/`)**: Feature Store `gold_movies_features.parquet` (0% null `metadata_soup`) + `gold_manifest.json`.
3. **Machine Learning SLAs**:
   - **Recommender Query Latency**: `< 25 ms` per top-$K$ recommendation query using sparse CSR matrix multiplication.
   - **Sentiment Classifier Quality**: Variant B (negation-preserving TF-IDF + Balanced Logistic Regression, `class_weight='balanced'`, unreliable/unlabeled ratings dropped from training, stratified `80/20` split `random_state=42`). Regression guardrails on the **clean test set**: `accuracy >= 0.83`, `balanced_accuracy >= 0.79`, `macro_f1 >= 0.78`, `roc_auc >= 0.89` — calibrated as `~mean - 3*std` floors from 5-fold × 3-repeat Stratified CV (`accuracy 0.8513 ± 0.0066`, `balanced_accuracy 0.8182 ± 0.0075`, `macro_f1 0.8042 ± 0.0080`, `roc_auc 0.9086 ± 0.0042`) to prevent split-variance false alarms while catching true regressions.
4. **Security & Secrets**:
   - Never hardcode `TMDB_API_KEY` or credentials in source code or documentation. Always load via `.env` and `python-dotenv`.

---

## 3. Inter-Agent Handoff Protocol

Whenever any code or data modification occurs, follow this strict pipeline execution and verification sequence:
1. **Ingestion Update** $\rightarrow$ Run `python src/ingestion/validate_bronze.py` $\rightarrow$ Verify `data/raw/bronze_manifest.json`.
2. **Silver ETL Update** $\rightarrow$ Run `python src/pipeline/transform_silver.py` & `python src/pipeline/validate_silver.py` $\rightarrow$ Verify `data/silver/silver_manifest.json`.
3. **Gold & ML Update** $\rightarrow$ Run `python src/pipeline/build_gold.py`, `python src/models/train_recommendation.py`, `python src/models/train_sentiment.py`, and `python src/models/validate_gold.py` $\rightarrow$ Verify `data/gold/gold_manifest.json` and `models/sentiment_metrics.json`.
4. **Documentation & Thesis Audit** $\rightarrow$ Run `.agents/skills/qa-thesis-auditor/scripts/audit_project_sync.py` to ensure `README.md` and `docs/` reflect the exact row counts, file sizes, and ML metrics from the manifests.
