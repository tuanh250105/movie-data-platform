"""
Repeated Stratified K-Fold Cross-Validation Script (5 folds x 3 repeats = 15 folds)
for Sentiment Analysis variants:
  - Baseline: default ENGLISH_STOP_WORDS, trained on full train fold.
  - Variant A: negation-preserving stop words, trained on full train fold.
  - Variant B: negation-preserving stop words, drops unreliable/unlabeled reviews
               from each train fold and evaluates on the clean test fold.

Reports mean +/- std for Accuracy, Macro F1, Balanced Accuracy, ROC-AUC, and Negative F1.
"""

import os
import sys
import json
import sklearn
import numpy as np
import pandas as pd
from sklearn.model_selection import RepeatedStratifiedKFold
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    f1_score,
    roc_auc_score,
)

MODELS_SRC_DIR = os.path.dirname(os.path.abspath(__file__))
if MODELS_SRC_DIR not in sys.path:
    sys.path.insert(0, MODELS_SRC_DIR)

from train_sentiment import (
    PROJECT_ROOT,
    RAW_DIR,
    SILVER_DIR,
    RANDOM_STATE,
    SENTIMENT_STOP_WORDS,
    build_sentiment_pipeline,
    get_unreliable_mask,
)

DEFAULT_OUTPUT_PATH = os.path.join(
    PROJECT_ROOT, "tests", "baselines", "sentiment_cv_5x3.json"
)


def _score_fold(pipeline, X_eval: np.ndarray, y_eval: np.ndarray) -> dict:
    y_pred = pipeline.predict(X_eval)
    y_prob = pipeline.predict_proba(X_eval)[:, 1]
    return {
        "accuracy": float(accuracy_score(y_eval, y_pred)),
        "macro_f1": float(f1_score(y_eval, y_pred, average="macro")),
        "balanced_accuracy": float(balanced_accuracy_score(y_eval, y_pred)),
        "roc_auc": float(roc_auc_score(y_eval, y_prob)),
        "negative_f1": float(f1_score(y_eval, y_pred, pos_label=0)),
    }


def run_sentiment_cv(n_splits: int = 5, n_repeats: int = 3, output_path: str = DEFAULT_OUTPUT_PATH) -> dict:
    reviews_path = os.path.join(SILVER_DIR, "silver_reviews.parquet")
    flags_path = os.path.join(RAW_DIR, "reviews_rating_flags.csv")

    df_raw = pd.read_parquet(reviews_path)
    df_raw["word_count"] = df_raw["review_text"].fillna("").astype(str).str.split().str.len()
    df = df_raw[df_raw["word_count"] >= 10].copy().reset_index(drop=True)

    rating_num = pd.to_numeric(df["rating"], errors="coerce")
    y_old = (rating_num.fillna(7.0) >= 6.0).astype(int).to_numpy()
    X_all = np.array(df["review_text"].tolist(), dtype=object)
    unreliable_mask = get_unreliable_mask(df, flags_path)

    total_folds = n_splits * n_repeats
    print(
        f"Running RepeatedStratifiedKFold ({n_splits} folds x {n_repeats} repeats = {total_folds} folds) "
        f"on {len(df)} filtered reviews (unreliable={int(unreliable_mask.sum())})...",
        flush=True,
    )

    rskf = RepeatedStratifiedKFold(n_splits=n_splits, n_repeats=n_repeats, random_state=RANDOM_STATE)
    records = {
        "baseline_full": [],
        "baseline_clean": [],
        "variant_a_full": [],
        "variant_a_clean": [],
        "variant_b_clean": [],
    }

    for fold_i, (tr_idx, te_idx) in enumerate(rskf.split(X_all, y_old), 1):
        tr_clean = tr_idx[~unreliable_mask[tr_idx]]
        te_clean = te_idx[~unreliable_mask[te_idx]]

        pb = build_sentiment_pipeline(stop_words="english").fit(X_all[tr_idx], y_old[tr_idx])
        records["baseline_full"].append(_score_fold(pb, X_all[te_idx], y_old[te_idx]))
        records["baseline_clean"].append(_score_fold(pb, X_all[te_clean], y_old[te_clean]))

        pa = build_sentiment_pipeline(stop_words=SENTIMENT_STOP_WORDS).fit(X_all[tr_idx], y_old[tr_idx])
        records["variant_a_full"].append(_score_fold(pa, X_all[te_idx], y_old[te_idx]))
        records["variant_a_clean"].append(_score_fold(pa, X_all[te_clean], y_old[te_clean]))

        pvb = build_sentiment_pipeline(stop_words=SENTIMENT_STOP_WORDS).fit(X_all[tr_clean], y_old[tr_clean])
        records["variant_b_clean"].append(_score_fold(pvb, X_all[te_clean], y_old[te_clean]))

        if fold_i % n_splits == 0:
            print(f"  Completed fold {fold_i}/{total_folds}", flush=True)

    metrics_list = ["accuracy", "macro_f1", "balanced_accuracy", "roc_auc", "negative_f1"]
    summary = {}
    print("\n" + "=" * 88)
    print(f"REPEATED STRATIFIED K-FOLD CV SUMMARY ({n_splits}x{n_repeats} = {total_folds} folds, mean +/- std)")
    print("=" * 88)
    for key, fold_list in records.items():
        summary[key] = {}
        parts = []
        for m in metrics_list:
            vals = [r[m] for r in fold_list]
            mean_v = round(float(np.mean(vals)), 4)
            std_v = round(float(np.std(vals, ddof=1)), 4)
            summary[key][m] = {"mean": mean_v, "std": std_v}
            parts.append(f"{m}={mean_v:.4f}+/-{std_v:.4f}")
        print(f"  {key:16s} | " + " | ".join(parts))
    print("=" * 88)

    payload = {
        "n_splits": n_splits,
        "n_repeats": n_repeats,
        "random_state": RANDOM_STATE,
        "sklearn_version": sklearn.__version__,
        "filtered_rows": len(df),
        "unreliable_rows": int(unreliable_mask.sum()),
        "results": summary,
    }
    if output_path:
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        print(f"\nSaved CV summary to: {output_path}")

    return payload


if __name__ == "__main__":
    run_sentiment_cv()
