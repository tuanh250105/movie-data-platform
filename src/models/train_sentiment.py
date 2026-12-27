"""
Sentiment Analysis Model Training Script (Variant B — Production).
Trains TF-IDF (preserving key negation terms) + Balanced Logistic Regression
on clean labeled user movie reviews (excluding unreliable/unlabeled ratings
from training) and evaluates on both clean test (primary) and full test
(secondary) splits.
Outputs:
  - models/sentiment_pipeline.joblib
  - models/sentiment_metrics.json
  - tests/baselines/sentiment_split_ids.json
"""

import os
import json
import joblib
import sklearn
import pandas as pd
import numpy as np
from sklearn.model_selection import train_test_split
from sklearn.feature_extraction.text import TfidfVectorizer, ENGLISH_STOP_WORDS
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer

try:
    from .text_features import transform_negation_corpus
except ImportError:
    from text_features import transform_negation_corpus
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
    classification_report,
    confusion_matrix,
)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RAW_DIR = os.getenv("RAW_DIR", os.getenv("BRONZE_DIR", os.path.join(PROJECT_ROOT, "data", "raw")))
SILVER_DIR = os.getenv("SILVER_DIR", os.path.join(PROJECT_ROOT, "data", "silver"))
MODELS_DIR = os.getenv("MODELS_DIR", os.path.join(PROJECT_ROOT, "models"))
SPLIT_IDS_PATH = os.getenv(
    "SPLIT_IDS_PATH",
    os.path.join(PROJECT_ROOT, "tests", "baselines", "sentiment_split_ids.json"),
)

os.makedirs(MODELS_DIR, exist_ok=True)

# Negation terms preserved from scikit-learn's ENGLISH_STOP_WORDS (Variant A / B)
NEGATION_KEEP_WORDS = {
    "not", "no", "never", "nor", "cannot", "nothing",
    "none", "neither", "nobody", "nowhere", "without",
}
SENTIMENT_STOP_WORDS = sorted(list(ENGLISH_STOP_WORDS - NEGATION_KEEP_WORDS))
RANDOM_STATE = 42


def get_unreliable_mask(df: pd.DataFrame, flags_path: str) -> np.ndarray:
    """
    Identifies reviews with unreliable/unlabeled ratings:
    missing rating (NaN) OR rating == 7.0 unless reviews_rating_flags.csv
    explicitly confirms rating_is_null == False.
    Falls back to sentiment_label == 'unlabeled' if the flags file is absent.
    """
    rating_num = pd.to_numeric(df["rating"], errors="coerce")
    if os.path.exists(flags_path):
        flags_df = pd.read_csv(flags_path)
        is_null_bool = (
            flags_df["rating_is_null"]
            .astype(str)
            .str.strip()
            .str.lower()
            .isin(["true", "1"])
        )
        confirmed_not_null_ids = set(flags_df.loc[~is_null_bool, "review_id"].astype(str))
        mask = rating_num.isna() | (
            (rating_num == 7.0) & (~df["review_id"].astype(str).isin(confirmed_not_null_ids))
        )
        return mask.to_numpy(dtype=bool)

    if "sentiment_label" in df.columns:
        return (df["sentiment_label"].astype(str) == "unlabeled").to_numpy(dtype=bool)
    return rating_num.isna().to_numpy(dtype=bool)


def build_sentiment_pipeline(stop_words=None) -> Pipeline:
    """Builds the M1 Negation-Scope TF-IDF Word (1,3) + Balanced Logistic Regression (C=2.0) pipeline."""
    if stop_words is None:
        stop_words = SENTIMENT_STOP_WORDS
    return Pipeline([
        ("neg_scope", FunctionTransformer(transform_negation_corpus, validate=False)),
        (
            "tfidf",
            TfidfVectorizer(
                max_features=25000,
                ngram_range=(1, 3),
                min_df=2,
                sublinear_tf=True,
                stop_words=stop_words,
                token_pattern=r"(?u)\b[A-Za-z_]{2,}\b",
            ),
        ),
        (
            "clf",
            LogisticRegression(
                class_weight="balanced",
                max_iter=1000,
                random_state=RANDOM_STATE,
                C=2.0,
                solver="lbfgs",
            ),
        ),
    ])


def evaluate_split(pipeline: Pipeline, X_eval: np.ndarray, y_eval: np.ndarray) -> dict:
    """Computes full classification metrics and confusion matrix on an evaluation split."""
    y_pred = pipeline.predict(X_eval)
    y_prob = pipeline.predict_proba(X_eval)[:, 1]
    cm = confusion_matrix(y_eval, y_pred).tolist()
    return {
        "samples": int(len(y_eval)),
        "accuracy": round(float(accuracy_score(y_eval, y_pred)), 4),
        "balanced_accuracy": round(float(balanced_accuracy_score(y_eval, y_pred)), 4),
        "macro_f1": round(float(f1_score(y_eval, y_pred, average="macro")), 4),
        "weighted_f1": round(float(f1_score(y_eval, y_pred, average="weighted")), 4),
        "roc_auc": round(float(roc_auc_score(y_eval, y_prob)), 4),
        "positive_class": {
            "precision": round(float(precision_score(y_eval, y_pred, pos_label=1)), 4),
            "recall": round(float(recall_score(y_eval, y_pred, pos_label=1)), 4),
            "f1_score": round(float(f1_score(y_eval, y_pred, pos_label=1)), 4),
        },
        "negative_class": {
            "precision": round(float(precision_score(y_eval, y_pred, pos_label=0)), 4),
            "recall": round(float(recall_score(y_eval, y_pred, pos_label=0)), 4),
            "f1_score": round(float(f1_score(y_eval, y_pred, pos_label=0)), 4),
        },
        "confusion_matrix": {
            "true_negative": int(cm[0][0]),
            "false_positive": int(cm[0][1]),
            "false_negative": int(cm[1][0]),
            "true_positive": int(cm[1][1]),
        },
    }


def train_sentiment_model():
    print("Training Sentiment Analysis Classifier (Variant B)...\n", flush=True)

    reviews_path = os.path.join(SILVER_DIR, "silver_reviews.parquet")
    flags_path = os.path.join(RAW_DIR, "reviews_rating_flags.csv")
    if not os.path.exists(reviews_path):
        raise FileNotFoundError(
            f"Missing Silver reviews dataset: {reviews_path}. Run transform_silver.py first."
        )

    print(f"[Sentiment 1/4] Loading Silver reviews: {reviews_path}...", flush=True)
    df_rev = pd.read_parquet(reviews_path)
    initial_len = len(df_rev)

    # 1. Filter noisy short reviews (< 10 words) BEFORE splitting
    df_rev["word_count"] = df_rev["review_text"].fillna("").astype(str).str.split().str.len()
    df_rev = df_rev[df_rev["word_count"] >= 10].copy().reset_index(drop=True)
    filtered_len = len(df_rev)
    print(
        f"Loaded {initial_len} reviews | Kept {filtered_len} reviews "
        f"(removed {initial_len - filtered_len} short reviews < 10 words)."
    )

    # 2. Construct standard stratified split on filtered rows (reproducible across variants)
    rating_num = pd.to_numeric(df_rev["rating"], errors="coerce")
    y_old = (rating_num.fillna(7.0) >= 6.0).astype(int).to_numpy()
    X_all = np.array(df_rev["review_text"].tolist(), dtype=object)
    review_ids = df_rev["review_id"].astype(str).to_numpy()

    unreliable_mask = get_unreliable_mask(df_rev, flags_path)

    print("\n[Sentiment 2/4] Creating Stratified 80/20 Split & Filtering Unreliable Labels...", flush=True)
    idx_tr, idx_te = train_test_split(
        np.arange(filtered_len),
        test_size=0.20,
        stratify=y_old,
        random_state=RANDOM_STATE,
    )
    idx_tr_clean = np.array([i for i in idx_tr if not unreliable_mask[i]], dtype=int)
    idx_te_clean = np.array([i for i in idx_te if not unreliable_mask[i]], dtype=int)

    dropped_train = int(len(idx_tr) - len(idx_tr_clean))
    dropped_test = int(len(idx_te) - len(idx_te_clean))

    # Persist train/test review_id split for full reproducibility
    os.makedirs(os.path.dirname(SPLIT_IDS_PATH), exist_ok=True)
    split_payload = {
        "description": (
            "Reproducible train/test review_id split on filtered silver_reviews.parquet "
            "(word_count >= 10, random_state=42, stratify=y_old where y_old=(rating.fillna(7.0) >= 6.0))."
        ),
        "random_state": RANDOM_STATE,
        "total_filtered_rows": filtered_len,
        "train_count": int(len(idx_tr)),
        "test_count": int(len(idx_te)),
        "train_clean_count": int(len(idx_tr_clean)),
        "test_clean_count": int(len(idx_te_clean)),
        "train_unlabeled_count": dropped_train,
        "test_unlabeled_count": dropped_test,
        "train_review_ids": review_ids[idx_tr].tolist(),
        "test_review_ids": review_ids[idx_te].tolist(),
    }
    with open(SPLIT_IDS_PATH, "w", encoding="utf-8") as f:
        json.dump(split_payload, f, indent=2)

    X_train = X_all[idx_tr_clean]
    y_train = y_old[idx_tr_clean]
    pos_train = int((y_train == 1).sum())
    neg_train = int((y_train == 0).sum())
    print(
        f"Train Clean: {len(X_train)} samples (dropped {dropped_train} unreliable) | "
        f"Pos: {pos_train} ({pos_train/len(X_train)*100:.1f}%) | Neg: {neg_train} ({neg_train/len(X_train)*100:.1f}%)"
    )
    print(
        f"Test Clean (primary): {len(idx_te_clean)} samples (dropped {dropped_test} unreliable) | "
        f"Test Full (secondary): {len(idx_te)} samples"
    )

    # 3. Fit Variant B Pipeline (preserving negation stopwords)
    print("[Sentiment 3/4] Fitting TF-IDF (negation-aware) + Balanced Logistic Regression...", flush=True)
    pipeline = build_sentiment_pipeline(stop_words=SENTIMENT_STOP_WORDS)
    pipeline.fit(X_train, y_train)

    # 4. Evaluate on Primary (Clean Test) and Secondary (Full Test)
    print("[Sentiment 4/4] Evaluating Model Performance on Clean & Full Test Sets...\n", flush=True)
    clean_metrics = evaluate_split(pipeline, X_all[idx_te_clean], y_old[idx_te_clean])
    full_metrics = evaluate_split(pipeline, X_all[idx_te], y_old[idx_te])

    metrics = {
        "model_type": "TF-IDF (Negation-Preserving) + Balanced Logistic Regression",
        "variant_name": "variant_b",
        "evaluation_scope": "clean_test",
        "random_state": RANDOM_STATE,
        "sklearn_version": sklearn.__version__,
        "total_reviews": filtered_len,
        "train_samples": int(len(idx_tr_clean)),
        "test_samples": int(len(idx_te_clean)),
        "dropped_samples_train": dropped_train,
        "dropped_samples_test": dropped_test,
        # Primary metrics (Clean Test Set)
        "accuracy": clean_metrics["accuracy"],
        "balanced_accuracy": clean_metrics["balanced_accuracy"],
        "macro_f1": clean_metrics["macro_f1"],
        "weighted_f1": clean_metrics["weighted_f1"],
        "roc_auc": clean_metrics["roc_auc"],
        "positive_class": clean_metrics["positive_class"],
        "negative_class": clean_metrics["negative_class"],
        "confusion_matrix": clean_metrics["confusion_matrix"],
        # Explicit split breakdowns
        "clean_test": clean_metrics,
        "full_test": full_metrics,
    }

    cm = clean_metrics["confusion_matrix"]
    print("=" * 70)
    print("SENTIMENT CLASSIFIER EVALUATION REPORT (PRIMARY: CLEAN TEST SET)")
    print("=" * 70)
    print(f"Accuracy:          {clean_metrics['accuracy']*100:.2f}%")
    print(f"Balanced Accuracy: {clean_metrics['balanced_accuracy']*100:.2f}%")
    print(f"Macro F1-Score:    {clean_metrics['macro_f1']*100:.2f}%")
    print(f"ROC-AUC:           {clean_metrics['roc_auc']:.4f}")
    print(f"Negative F1:       {clean_metrics['negative_class']['f1_score']:.4f}")
    print(
        f"Confusion Matrix:  TN={cm['true_negative']}, FP={cm['false_positive']} | "
        f"FN={cm['false_negative']}, TP={cm['true_positive']}"
    )
    print("\nClassification Report (Clean Test):")
    print(
        classification_report(
            y_old[idx_te_clean],
            pipeline.predict(X_all[idx_te_clean]),
            target_names=["negative", "positive"],
        )
    )
    print(
        f"[Secondary: Full Test ({full_metrics['samples']} samples)] "
        f"Acc={full_metrics['accuracy']:.4f} | BalAcc={full_metrics['balanced_accuracy']:.4f} | "
        f"MacroF1={full_metrics['macro_f1']:.4f} | ROC-AUC={full_metrics['roc_auc']:.4f}"
    )
    print("=" * 70)

    # Save Main Production Artifacts
    pipeline_path = os.path.join(MODELS_DIR, "sentiment_pipeline.joblib")
    metrics_path = os.path.join(MODELS_DIR, "sentiment_metrics.json")

    joblib.dump(pipeline, pipeline_path, compress=3)
    with open(metrics_path, "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)

    size_kb = round(os.path.getsize(pipeline_path) / 1024, 2)
    print(f"\nSaved Pipeline Artifact: {pipeline_path} ({size_kb} KB)")
    print(f"Saved Metrics Report:    {metrics_path}")
    print(f"Saved Split IDs:         {SPLIT_IDS_PATH}")
    print("\nSentiment Model Training Completed.")
    return pipeline, metrics


if __name__ == "__main__":
    train_sentiment_model()
