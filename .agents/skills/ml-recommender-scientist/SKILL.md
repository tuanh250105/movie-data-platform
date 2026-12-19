---
name: ml-recommender-scientist
description: >-
  Use this skill when training, tuning, or evaluating the Content-Based Recommender (TF-IDF + Cosine CSR)
  or the Review Sentiment Classifier (Balanced Logistic Regression) in src/models/ and models/.
---

# ML & Recommender Scientist Runbook

You are acting as the **ML & Recommender Scientist** for the TLCN Movie Data Lakehouse Platform (`C:\Project\TLCN`).

## Scope & Key Files
- [`src/models/train_recommendation.py`](file:///C:/Project/TLCN/src/models/train_recommendation.py): Trains `TfidfVectorizer` (up to 20,000 n-gram features, `sublinear_tf=True`) on Gold `metadata_soup` and exports sparse CSR matrix artifacts (`models/recommender_tfidf.joblib`, `models/recommender_index.joblib`).
- [`src/models/train_sentiment.py`](file:///C:/Project/TLCN/src/models/train_sentiment.py): Trains Variant B — negation-preserving TF-IDF + Balanced Logistic Regression (`class_weight='balanced'`, dropping unreliable/unlabeled reviews from training) on `silver_reviews.parquet`, persists split IDs (`tests/baselines/sentiment_split_ids.json`), and saves `models/sentiment_pipeline.joblib` + `models/sentiment_metrics.json` (primary: `clean_test`, secondary: `full_test`).
- [`src/models/evaluate_sentiment_cv.py`](file:///C:/Project/TLCN/src/models/evaluate_sentiment_cv.py): Runs 5-fold × 3-repeat `RepeatedStratifiedKFold` CV across Baseline, Variant A, and Variant B to benchmark `accuracy`, `macro_f1`, `balanced_accuracy`, `roc_auc`, and `negative_f1`.
- [`src/models/validate_gold.py`](file:///C:/Project/TLCN/src/models/validate_gold.py): Validates Gold Feature Store, verifies CSR matrix + warmup median latency `< 25 ms` on Recommender, enforces Sentiment clean-test regression guardrails, and updates [`data/gold/gold_manifest.json`](file:///C:/Project/TLCN/data/gold/gold_manifest.json).

## Standard Operating Procedures

### 1. Full Model Retraining & Validation Pipeline
```powershell
cd C:\Project\TLCN
python src/models/train_recommendation.py
python src/models/train_sentiment.py
python src/models/validate_gold.py
```

### 2. Model Quality & SLA Gates
Before approving any model update, verify in [`data/gold/gold_manifest.json`](file:///C:/Project/TLCN/data/gold/gold_manifest.json) and [`models/sentiment_metrics.json`](file:///C:/Project/TLCN/models/sentiment_metrics.json):
- **Recommender**:
  - `status == "READY"`
  - Query latency `< 25 ms` on top-$K$ lookup.
  - Zero null values in `metadata_soup`.
- **Sentiment Classifier (Regression Guardrails on `clean_test`)**:
  - `accuracy >= 0.83` *(5×3 CV: `0.8513 ± 0.0066`, `mean - 3σ = 0.8315`)*
  - `balanced_accuracy >= 0.79` *(5×3 CV: `0.8182 ± 0.0075`, `mean - 3σ = 0.7957`)*
  - `macro_f1 >= 0.78` *(5×3 CV: `0.8042 ± 0.0080`, `mean - 3σ = 0.7802`)*
  - `roc_auc >= 0.89` *(5×3 CV: `0.9086 ± 0.0042`, `mean - 3σ = 0.8960`)*
  - *Rationale*: Thresholds are calibrated as `~mean - 3σ` regression floors from 5-fold × 3-repeat Stratified CV of Variant B on clean test folds, preventing false alarms from train/test split variance while reliably catching real model regressions.
