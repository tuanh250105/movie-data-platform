"""
Gold Layer and Machine Learning Models Validation Script.
Validates the Gold Feature Store, Silver-to-Gold ID parity, trained Recommender,
and Sentiment models. Performs end-to-end smoke testing and generates gold_manifest.json.
"""

import os
import sys
import json
import time
import joblib
import numpy as np
import pandas as pd
import scipy.sparse

MODELS_SRC_DIR = os.path.dirname(os.path.abspath(__file__))
if MODELS_SRC_DIR not in sys.path:
    sys.path.insert(0, MODELS_SRC_DIR)

PROJECT_ROOT = os.path.abspath(os.path.join(MODELS_SRC_DIR, "..", ".."))
SILVER_DIR = os.getenv("SILVER_DIR", os.path.join(PROJECT_ROOT, "data", "silver"))
GOLD_DIR = os.getenv("GOLD_DIR", os.path.join(PROJECT_ROOT, "data", "gold"))
MODELS_DIR = os.getenv("MODELS_DIR", os.path.join(PROJECT_ROOT, "models"))
MANIFEST_PATH = os.path.join(GOLD_DIR, "gold_manifest.json")


def _write_manifest_if_possible(manifest: dict) -> None:
    if os.getenv("GOLD_MANIFEST_WRITE", "1") == "0":
        print(f"\nGold Layer Manifest write skipped (GOLD_MANIFEST_WRITE=0) [Status: {manifest['status']}]")
        return
    if os.path.isdir(GOLD_DIR):
        with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
        print(f"\nGold Layer Manifest saved to: {MANIFEST_PATH} [Status: {manifest['status']}]")


def _fail_and_exit(errors: list) -> None:
    print(f"\nGold Layer Validation FAILED with {len(errors)} error(s):")
    for idx, err in enumerate(errors, 1):
        print(f"  {idx}. {err}")
    sys.exit(1)


def validate_gold_layer():
    print("Inspecting and Validating Gold Layer and AI Models...\n", flush=True)

    ingestion_time = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    checks = {}
    errors = []

    gold_features_path = os.path.join(GOLD_DIR, "gold_movies_features.parquet")
    if not os.path.exists(gold_features_path):
        err = f"Missing Gold feature table: {gold_features_path}"
        print(f"[Validation Error] {err}")
        errors.append(err)
        checks["gold_features_exists"] = {"passed": False, "path": gold_features_path}
        manifest = {
            "pipeline_name": "Movies_Lakehouse_Gold_FeatureStore_and_ML",
            "timestamp": ingestion_time,
            "status": "FAILED",
            "checks": checks,
            "errors": errors,
            "feature_store": {},
            "models": {},
        }
        _write_manifest_if_possible(manifest)
        _fail_and_exit(errors)

    try:
        df_gold = pd.read_parquet(gold_features_path)
    except Exception as e:
        err = f"Failed to read Gold feature table ({gold_features_path}): {e}"
        print(f"[Validation Error] {err}")
        errors.append(err)
        checks["gold_features_exists"] = {"passed": False, "path": gold_features_path, "error": str(e)}
        manifest = {
            "pipeline_name": "Movies_Lakehouse_Gold_FeatureStore_and_ML",
            "timestamp": ingestion_time,
            "status": "FAILED",
            "checks": checks,
            "errors": errors,
            "feature_store": {},
            "models": {},
        }
        _write_manifest_if_possible(manifest)
        _fail_and_exit(errors)

    checks["gold_features_exists"] = {"passed": True, "path": gold_features_path}

    row_count = len(df_gold)
    col_count = len(df_gold.columns)
    size_kb = round(os.path.getsize(gold_features_path) / 1024, 2)

    # 1. ID Integrity Check (non-null & unique)
    if "id" not in df_gold.columns:
        err = "Missing required 'id' column in gold_movies_features.parquet"
        print(f"[Validation Error] {err}")
        errors.append(err)
        checks["id_integrity"] = {"passed": False, "missing_column": True}
    else:
        null_ids = int(df_gold["id"].isna().sum())
        is_unique = bool(df_gold["id"].is_unique)
        duplicate_ids = int(df_gold["id"].duplicated().sum())
        id_passed = (null_ids == 0) and is_unique
        checks["id_integrity"] = {
            "passed": id_passed,
            "null_ids": null_ids,
            "duplicate_ids": duplicate_ids,
            "is_unique": is_unique,
        }
        if null_ids > 0:
            err = f"Gold ID integrity violation: found {null_ids} null ID(s) in gold_movies_features"
            print(f"[Validation Error] {err}")
            errors.append(err)
        if not is_unique:
            err = f"Gold ID integrity violation: found {duplicate_ids} duplicate ID(s) in gold_movies_features"
            print(f"[Validation Error] {err}")
            errors.append(err)

    # 2. Silver-to-Gold ID Parity Check
    silver_movies_path = os.path.join(SILVER_DIR, "silver_movies.parquet")
    if not os.path.exists(silver_movies_path):
        err = f"Missing Silver movies table for parity check: {silver_movies_path}"
        print(f"[Validation Error] {err}")
        errors.append(err)
        checks["silver_to_gold_parity"] = {
            "passed": False,
            "silver_path": silver_movies_path,
            "missing_silver_file": True,
        }
    elif "id" not in df_gold.columns:
        checks["silver_to_gold_parity"] = {
            "passed": False,
            "reason": "Missing 'id' column in Gold table",
        }
    else:
        try:
            df_silver = pd.read_parquet(silver_movies_path, columns=["id"])
            gold_ids = set(df_gold["id"].dropna().astype(int))
            silver_ids = set(df_silver["id"].dropna().astype(int))
            diff_ids = sorted(silver_ids.symmetric_difference(gold_ids))
            missing_in_gold = sorted(silver_ids - gold_ids)
            extra_in_gold = sorted(gold_ids - silver_ids)
            parity_passed = len(diff_ids) == 0

            checks["silver_to_gold_parity"] = {
                "passed": parity_passed,
                "silver_distinct_ids": len(silver_ids),
                "gold_distinct_ids": len(gold_ids),
                "differing_id_count": len(diff_ids),
                "missing_in_gold_count": len(missing_in_gold),
                "extra_in_gold_count": len(extra_in_gold),
                "sample_differing_ids": diff_ids[:10],
            }
            if not parity_passed:
                err = (
                    f"Silver-to-Gold ID parity mismatch: {len(diff_ids)} differing ID(s) "
                    f"(missing_in_gold={len(missing_in_gold)}, extra_in_gold={len(extra_in_gold)}, "
                    f"sample={diff_ids[:10]})"
                )
                print(f"[Validation Error] {err}")
                errors.append(err)
        except Exception as e:
            err = f"Failed Silver-to-Gold ID parity check ({silver_movies_path}): {e}"
            print(f"[Validation Error] {err}")
            errors.append(err)
            checks["silver_to_gold_parity"] = {"passed": False, "error": str(e)}

    # 3. Metadata Soup Quality Check (non-NaN & non-empty string)
    null_soup = -1
    empty_soup = -1
    if "metadata_soup" not in df_gold.columns:
        err = "Missing required 'metadata_soup' column in gold_movies_features.parquet"
        print(f"[Validation Error] {err}")
        errors.append(err)
        checks["metadata_soup_quality"] = {"passed": False, "missing_column": True}
    else:
        null_soup = int(df_gold["metadata_soup"].isna().sum())
        empty_soup = int((df_gold["metadata_soup"].fillna("").astype(str).str.strip() == "").sum())
        soup_passed = (null_soup == 0) and (empty_soup == 0)
        checks["metadata_soup_quality"] = {
            "passed": soup_passed,
            "null_soup_count": null_soup,
            "empty_soup_count": empty_soup,
        }
        if not soup_passed:
            err = (
                f"Metadata soup quality violation: null_soup={null_soup}, "
                f"empty_or_whitespace_soup={empty_soup}"
            )
            print(f"[Validation Error] {err}")
            errors.append(err)

    print(
        f"[Gold Verified] gold_movies_features | Rows: {row_count:6d} | Cols: {col_count:2d} | "
        f"Size: {size_kb:8.2f} KB | Null Soup: {null_soup} | Empty Soup: {empty_soup}"
    )

    # 4. Check Recommender Artifacts & Smoke Test
    tfidf_path = os.path.join(MODELS_DIR, "recommender_tfidf.joblib")
    index_path = os.path.join(MODELS_DIR, "recommender_index.joblib")
    recommender_status = (
        "READY" if os.path.exists(tfidf_path) and os.path.exists(index_path) else "NOT_TRAINED"
    )

    rec_smoke_test = "SKIPPED"
    rec_passed = False
    is_csr_matrix = False
    rec_median_latency_ms = None
    rec_latency_sla_ms = 25.0
    rec_latency_sla_passed = False
    if recommender_status != "READY":
        err = f"Recommender model is NOT_TRAINED (missing artifacts in {MODELS_DIR})"
        print(f"[Validation Error] {err}")
        errors.append(err)
    else:
        try:
            from train_recommendation import MovieRecommender

            tfidf_dict = joblib.load(tfidf_path)
            df_idx = joblib.load(index_path)
            tfidf_matrix = tfidf_dict.get("tfidf_matrix")
            is_csr_matrix = bool(scipy.sparse.isspmatrix_csr(tfidf_matrix))
            if not is_csr_matrix:
                err = (
                    f"Recommender TF-IDF matrix is not a SciPy CSR sparse matrix "
                    f"(got {type(tfidf_matrix).__name__})"
                )
                print(f"[Validation Error] {err}")
                errors.append(err)

            rec = MovieRecommender(tfidf_dict["vectorizer"], tfidf_matrix, df_idx)
            if row_count == 0:
                rec_smoke_test = "FAILED (Gold feature table has 0 rows)"
                err = f"Recommender smoke test failed: {rec_smoke_test}"
                print(f"[Validation Error] {err}")
                errors.append(err)
            else:
                sample_queries = [
                    str(t) for t in df_gold["title"].head(20).tolist() if pd.notna(t) and str(t).strip()
                ]
                sample_query = sample_queries[0] if sample_queries else str(df_gold.iloc[0]["title"])
                # 1 warmup call before latency measurement
                warmup_recs = rec.recommend(sample_query, top_k=10)
                if not (isinstance(warmup_recs, list) and len(warmup_recs) > 0):
                    rec_smoke_test = f"FAILED (Returned empty recommendations for '{sample_query}')"
                    err = f"Recommender smoke test failed: {rec_smoke_test}"
                    print(f"[Validation Error] {err}")
                    errors.append(err)
                else:
                    latencies_ms = []
                    num_runs = 20
                    for i in range(num_runs):
                        q = sample_queries[i % len(sample_queries)]
                        t0 = time.perf_counter()
                        run_recs = rec.recommend(q, top_k=10)
                        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                        if not run_recs:
                            raise RuntimeError(f"Empty recommendations during latency benchmark for '{q}'")

                    rec_median_latency_ms = round(float(np.median(latencies_ms)), 3)
                    rec_latency_sla_passed = rec_median_latency_ms < rec_latency_sla_ms
                    if not rec_latency_sla_passed:
                        err = (
                            f"Recommender latency SLA violation: median {rec_median_latency_ms} ms "
                            f">= {rec_latency_sla_ms} ms ({num_runs} runs after 1 warmup)"
                        )
                        print(f"[Validation Error] {err}")
                        errors.append(err)

                    rec_passed = is_csr_matrix and rec_latency_sla_passed
                    rec_smoke_test = (
                        f"{'PASSED' if rec_passed else 'FAILED'} "
                        f"(CSR={is_csr_matrix}, median={rec_median_latency_ms} ms < {rec_latency_sla_ms} ms, "
                        f"runs={num_runs} after 1 warmup)"
                    )
        except Exception as e:
            rec_smoke_test = f"FAILED ({e})"
            err = f"Recommender smoke test raised exception: {e}"
            print(f"[Validation Error] {err}")
            errors.append(err)

    checks["recommender_model"] = {
        "passed": rec_passed,
        "status": recommender_status,
        "is_csr_matrix": is_csr_matrix,
        "median_latency_ms": rec_median_latency_ms,
        "latency_sla_ms": rec_latency_sla_ms,
        "latency_sla_passed": rec_latency_sla_passed,
        "smoke_test": rec_smoke_test,
    }

    # 5. Check Sentiment Artifacts & Smoke Test
    sentiment_path = os.path.join(MODELS_DIR, "sentiment_pipeline.joblib")
    metrics_path = os.path.join(MODELS_DIR, "sentiment_metrics.json")
    sentiment_status = (
        "READY" if os.path.exists(sentiment_path) and os.path.exists(metrics_path) else "NOT_TRAINED"
    )

    sentiment_metrics = {}
    if os.path.exists(metrics_path):
        try:
            with open(metrics_path, "r", encoding="utf-8") as f:
                sentiment_metrics = json.load(f)
        except Exception as e:
            err = f"Failed to parse sentiment_metrics.json: {e}"
            print(f"[Validation Error] {err}")
            errors.append(err)

    sent_smoke_test = "SKIPPED"
    sent_passed = False
    if sentiment_status != "READY":
        err = f"Sentiment Classifier is NOT_TRAINED (missing artifacts in {MODELS_DIR})"
        print(f"[Validation Error] {err}")
        errors.append(err)
    else:
        try:
            pipe = joblib.load(sentiment_path)
            pred = pipe.predict(["A great masterpiece with brilliant acting!"])[0]
            is_valid_int_label = (
                not isinstance(pred, bool)
                and isinstance(pred, (int, np.integer))
                and int(pred) in (0, 1)
            )
            is_valid_str_label = (
                isinstance(pred, (str, np.character))
                and str(pred).strip().lower() in ("positive", "negative")
            )
            if is_valid_int_label or is_valid_str_label:
                pred_clean = int(pred) if is_valid_int_label else str(pred).strip().lower()
                sent_smoke_test = f"PASSED (Predicted label: {pred_clean})"
                sent_passed = True
            else:
                sent_smoke_test = f"FAILED (Unexpected predicted label: {pred!r})"
                err = f"Sentiment Classifier smoke test failed: {sent_smoke_test}"
                print(f"[Validation Error] {err}")
                errors.append(err)
        except Exception as e:
            sent_smoke_test = f"FAILED ({e})"
            err = f"Sentiment Classifier smoke test raised exception: {e}"
            print(f"[Validation Error] {err}")
            errors.append(err)

    # Check 4 Sentiment regression guardrails on the clean test set
    # Calibrated from Variant B 5x3 RepeatedStratifiedKFold CV on clean folds (~mean - 3*std):
    #   accuracy=0.8513+/-0.0066, balanced_accuracy=0.8182+/-0.0075,
    #   macro_f1=0.8042+/-0.0080, roc_auc=0.9086+/-0.0042
    clean_metrics = sentiment_metrics.get("clean_test") or sentiment_metrics
    sentiment_sla_thresholds = {
        "accuracy": 0.83,
        "balanced_accuracy": 0.79,
        "macro_f1": 0.78,
        "roc_auc": 0.89,
    }
    sentiment_sla_values = {
        "accuracy": clean_metrics.get("accuracy"),
        "balanced_accuracy": clean_metrics.get("balanced_accuracy"),
        "macro_f1": clean_metrics.get("macro_f1"),
        "roc_auc": clean_metrics.get("roc_auc"),
    }
    sentiment_sla_details = {}
    sentiment_sla_passed = True
    for metric_key, min_threshold in sentiment_sla_thresholds.items():
        val = sentiment_sla_values.get(metric_key)
        metric_ok = isinstance(val, (int, float)) and not isinstance(val, bool) and float(val) >= min_threshold
        sentiment_sla_details[metric_key] = {
            "value": val,
            "min_threshold": min_threshold,
            "passed": metric_ok,
        }
        if not metric_ok:
            sentiment_sla_passed = False
            err = (
                f"Sentiment SLA violation for '{metric_key}': "
                f"value={val} < min_threshold={min_threshold}"
            )
            print(f"[Validation Error] {err}")
            errors.append(err)

    checks["sentiment_classifier_model"] = {
        "passed": sent_passed and sentiment_sla_passed,
        "status": sentiment_status,
        "smoke_test": sent_smoke_test,
        "sla_passed": sentiment_sla_passed,
        "sla_checks": sentiment_sla_details,
    }

    print(f"\n[Model Verified] Content-Based Recommender: {recommender_status} | Smoke Test: {rec_smoke_test}")
    print(f"[Model Verified] Sentiment Classifier:     {sentiment_status} | Smoke Test: {sent_smoke_test}")

    status = "SUCCESS" if len(errors) == 0 else "FAILED"

    manifest = {
        "pipeline_name": "Movies_Lakehouse_Gold_FeatureStore_and_ML",
        "timestamp": ingestion_time,
        "status": status,
        "checks": checks,
        "errors": errors,
        "feature_store": {
            "table_name": "gold_movies_features",
            "file_name": "gold_movies_features.parquet",
            "row_count": row_count,
            "col_count": col_count,
            "columns": list(df_gold.columns),
            "file_size_kb": size_kb,
        },
        "models": {
            "recommender": {
                "type": "TF-IDF Vectorizer + Cosine Similarity",
                "status": recommender_status,
                "smoke_test": rec_smoke_test,
            },
            "sentiment_classifier": {
                "type": "TF-IDF + Balanced Logistic Regression",
                "status": sentiment_status,
                "smoke_test": sent_smoke_test,
                "metrics": sentiment_metrics,
            },
        },
    }

    _write_manifest_if_possible(manifest)

    if status == "FAILED":
        _fail_and_exit(errors)

    return manifest


if __name__ == "__main__":
    validate_gold_layer()
