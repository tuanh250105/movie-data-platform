"""
Single Source of Truth Builder (docs/facts.json).
Aggregates verified metrics from Bronze/Silver/Gold manifests, Sentiment metrics,
CV 5x3 results, negation evaluation, API latency benchmarks, and live Gold/model
memory & quality statistics.

Usage:
    python docs/build_facts.py
"""

import json
import os
import sys
import joblib
import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MODELS_SRC = os.path.join(PROJECT_ROOT, "src", "models")
if MODELS_SRC not in sys.path:
    sys.path.insert(0, MODELS_SRC)

from train_recommendation import MovieRecommender

FACTS_OUT_PATH = os.path.join(PROJECT_ROOT, "docs", "facts.json")


def _load_json(rel_path: str) -> dict:
    full = os.path.join(PROJECT_ROOT, rel_path)
    with open(full, "r", encoding="utf-8") as f:
        return json.load(f)


def build_facts() -> dict:
    bronze = _load_json("data/raw/bronze_manifest.json")
    silver = _load_json("data/silver/silver_manifest.json")
    gold = _load_json("data/gold/gold_manifest.json")
    sent_metrics = _load_json("models/sentiment_metrics.json")
    cv_5x3 = _load_json("tests/baselines/sentiment_cv_5x3.json")
    var_eval = _load_json("tests/baselines/sentiment_variants_eval.json")
    api_bench = _load_json("tests/baselines/api_latency_benchmark.json")
    duckdb_bench = _load_json("tests/baselines/v2_phase1_duckdb_benchmark.json")
    recsys_eval = _load_json("tests/baselines/recsys_eval.json")
    phase10_eval = _load_json("tests/baselines/phase10_eval.json")
    docker_stats = _load_json("tests/baselines/v2_phase6_docker_stats.json")

    # Bronze table summaries
    bronze_tables = {t["table_name"]: t for t in bronze["tables"]}
    bronze_csv_kb = round(sum(t["csv_size_kb"] for t in bronze["tables"]), 2)
    bronze_pq_kb = round(sum(t["parquet_size_kb"] for t in bronze["tables"]), 2)
    bronze_savings_pct = round((1.0 - bronze_pq_kb / bronze_csv_kb) * 100.0, 2)

    # Silver table summaries
    silver_tables = {t["table_name"]: t for t in silver["tables"]}
    silver_pq_kb = round(sum(t["file_size_kb"] for t in silver["tables"]), 2)
    silver_csv_kb = 0.0
    for tname in silver_tables:
        csv_p = os.path.join(PROJECT_ROOT, "data", "silver", f"{tname}.csv")
        if os.path.exists(csv_p):
            silver_csv_kb += os.path.getsize(csv_p) / 1024.0
    silver_csv_kb = round(silver_csv_kb, 2)
    silver_savings_pct = round((1.0 - silver_pq_kb / silver_csv_kb) * 100.0, 2) if silver_csv_kb > 0 else 0.0

    # Gold summary
    gold_fs = gold["feature_store"]
    gold_pq_kb = float(gold_fs["file_size_kb"])
    gold_csv_p = os.path.join(PROJECT_ROOT, "data", "gold", "gold_movies_features.csv")
    gold_csv_kb = round(os.path.getsize(gold_csv_p) / 1024.0, 2) if os.path.exists(gold_csv_p) else 0.0
    gold_savings_pct = round((1.0 - gold_pq_kb / gold_csv_kb) * 100.0, 2) if gold_csv_kb > 0 else 0.0

    # CSR memory & dataset statistics
    tfidf_art = joblib.load(os.path.join(PROJECT_ROOT, "models", "recommender_tfidf.joblib"))
    df_idx = joblib.load(os.path.join(PROJECT_ROOT, "models", "recommender_index.joblib"))
    M = tfidf_art["tfidf_matrix"]
    M_T = M.T.tocsr()
    n_movies, n_terms = M.shape
    mib = 1024 ** 2
    gib = 1024 ** 3

    csr_data_b = int(M.data.nbytes)
    csr_indices_b = int(M.indices.nbytes)
    csr_indptr_b = int(M.indptr.nbytes)
    csr_total_b = csr_data_b + csr_indices_b + csr_indptr_b
    csr_t_total_b = int(M_T.data.nbytes + M_T.indices.nbytes + M_T.indptr.nbytes)
    dense_nv_b = n_movies * n_terms * 8
    dense_nn_b = n_movies * n_movies * 8

    df_gold = pd.read_parquet(os.path.join(PROJECT_ROOT, "data", "gold", "gold_movies_features.parquet"))
    df_bronze_mm = pd.read_parquet(os.path.join(PROJECT_ROOT, "data", "raw", "movies_metadata.parquet"), columns=["id", "media_type"])
    mt_vc = df_bronze_mm["media_type"].fillna("unknown").value_counts().to_dict()
    media_type_counts = {"movie": int(mt_vc.get("movie", 0)), "tv": int(mt_vc.get("tv", 0))}
    title_counts = df_gold["title"].fillna("").astype(str).str.strip().value_counts()
    dup_titles = title_counts[title_counts > 1]
    title_counts_ci = df_gold["title"].fillna("").astype(str).str.strip().str.lower().value_counts()
    dup_titles_ci = title_counts_ci[title_counts_ci > 1]
    empty_kw = int((df_gold["keywords_clean"].fillna("").astype(str).str.strip() == "").sum())
    pop_ge_100 = int((pd.to_numeric(df_gold["popularity"], errors="coerce") >= 100.0).sum())

    # Sentiment clean training distribution & class weights (computed dynamically from silver_reviews + split)
    rev_check = silver["checks"]["reviews_rating_integrity"]
    train_n = int(sent_metrics["train_samples"])
    clean_test = sent_metrics["clean_test"]
    full_test = sent_metrics["full_test"]
    split_ids_path = os.path.join(PROJECT_ROOT, "tests", "baselines", "sentiment_split_ids.json")
    silver_rev_path = os.path.join(PROJECT_ROOT, "data", "silver", "silver_reviews.parquet")
    if os.path.exists(split_ids_path) and os.path.exists(silver_rev_path):
        split_obj = _load_json(split_ids_path)
        tr_ids = set(map(str, split_obj["train_review_ids"]))
        df_rev = pd.read_parquet(silver_rev_path, columns=["review_id", "has_user_rating", "sentiment_label"])
        df_rev["review_id"] = df_rev["review_id"].astype(str)
        df_tr = df_rev[
            df_rev["review_id"].isin(tr_ids)
            & (df_rev["has_user_rating"] == True)
            & (df_rev["sentiment_label"].isin(["positive", "negative"]))
        ]
        n_pos_train = int((df_tr["sentiment_label"] == "positive").sum())
        n_neg_train = int((df_tr["sentiment_label"] == "negative").sum())
    else:
        n_pos_train = int(round(train_n * 0.76))
        n_neg_train = train_n - n_pos_train
    w_pos = round(train_n / (2.0 * max(1, n_pos_train)), 3)
    w_neg = round(train_n / (2.0 * max(1, n_neg_train)), 3)

    # Live recommender examples (with M2 dense embeddings if aligned)
    dense_path = os.path.join(PROJECT_ROOT, "models", "recommender_dense_fp16.npy")
    dense_emb = None
    if os.path.exists(dense_path):
        cand_dense = np.load(dense_path)
        if cand_dense.shape[0] == len(df_idx):
            dense_emb = cand_dense
    rec = MovieRecommender(tfidf_art["vectorizer"], M, df_idx, dense_embeddings=dense_emb)
    furie_recs = rec.recommend(567973, top_k=2, sort_by="final")
    interstellar_recs = rec.recommend(157336, top_k=3, sort_by="final")
    inception_recs = rec.recommend(27205, top_k=3, sort_by="final")

    sent_pipe_kb = round(os.path.getsize(os.path.join(PROJECT_ROOT, "models", "sentiment_pipeline.joblib")) / 1024.0, 2)

    facts = {
        "schema_version": "1.0",
        "project": {
            "name": "Movie and TV Show Data Lakehouse Platform",
            "author": "Lê Trần Tuấn Anh",
            "student_id": "23133003",
            "python_dev_version": "3.14.5",
            "docker_base_image": "python:3.14-slim",
            "sklearn_version": sent_metrics["sklearn_version"],
            "gunicorn_version": "27.0.1",
            "docker_image_size_mb": 923,
        },
        "bronze": {
            "status": bronze["status"],
            "timestamp": bronze["timestamp"],
            "total_tables": bronze["total_tables"],
            "total_records": bronze["total_records_ingested"],
            "movies_count": bronze_tables["movies_metadata"]["row_count"],
            "media_type_counts": media_type_counts,
            "reviews_count": bronze_tables["reviews"]["row_count"],
            "total_csv_kb": bronze_csv_kb,
            "total_parquet_kb": bronze_pq_kb,
            "total_csv_mb": round(bronze_csv_kb / 1024.0, 2),
            "total_parquet_mb": round(bronze_pq_kb / 1024.0, 2),
            "parquet_savings_pct": bronze_savings_pct,
            "tables": {
                name: {
                    "row_count": t["row_count"],
                    "col_count": t["col_count"],
                    "csv_size_kb": t["csv_size_kb"],
                    "parquet_size_kb": t["parquet_size_kb"],
                }
                for name, t in bronze_tables.items()
            },
        },
        "silver": {
            "status": silver["status"],
            "timestamp": silver["timestamp"],
            "total_tables": silver["total_tables"],
            "total_records": silver["total_records"],
            "movies_count": silver_tables["silver_movies"]["row_count"],
            "reviews_total": rev_check["total_reviews"],
            "reviews_rated": rev_check["rated_reviews_count"],
            "reviews_unlabeled": rev_check["unrated_reviews_count"],
            "reviews_positive": rev_check["positive_count"],
            "reviews_negative": rev_check["negative_count"],
            "reviews_positive_pct": round(rev_check["positive_count"] / rev_check["rated_reviews_count"] * 100.0, 2),
            "reviews_negative_pct": round(rev_check["negative_count"] / rev_check["rated_reviews_count"] * 100.0, 2),
            "total_parquet_kb": silver_pq_kb,
            "total_parquet_mb": round(silver_pq_kb / 1024.0, 2),
            "total_csv_kb": silver_csv_kb,
            "total_csv_mb": round(silver_csv_kb / 1024.0, 2),
            "parquet_savings_pct": silver_savings_pct,
            "tables": {
                name: {
                    "row_count": t["row_count"],
                    "col_count": t["col_count"],
                    "file_size_kb": t["file_size_kb"],
                }
                for name, t in silver_tables.items()
            },
        },
        "gold": {
            "status": gold["status"],
            "timestamp": gold["timestamp"],
            "row_count": gold_fs["row_count"],
            "col_count": gold_fs["col_count"],
            "parquet_size_kb": gold_pq_kb,
            "parquet_size_mb": round(gold_pq_kb / 1024.0, 2),
            "csv_size_kb": gold_csv_kb,
            "csv_size_mb": round(gold_csv_kb / 1024.0, 2),
            "parquet_savings_pct": gold_savings_pct,
            "null_soup_count": gold["checks"]["metadata_soup_quality"]["null_soup_count"],
            "empty_soup_count": gold["checks"]["metadata_soup_quality"]["empty_soup_count"],
        },
        "dataset_quality": {
            "duplicate_titles_definition": (
                "Exact match after trimming whitespace (title.str.strip(), case-sensitive). "
                "Case-insensitive normalization (title.str.strip().str.lower()) is also recorded below."
            ),
            "duplicate_titles_count": int(len(dup_titles)),
            "duplicate_movies_affected": int(dup_titles.sum()),
            "duplicate_movies_pct": round(int(dup_titles.sum()) / len(df_gold) * 100.0, 2),
            "duplicate_titles_case_insensitive_count": int(len(dup_titles_ci)),
            "duplicate_movies_case_insensitive_affected": int(dup_titles_ci.sum()),
            "duplicate_movies_case_insensitive_pct": round(int(dup_titles_ci.sum()) / len(df_gold) * 100.0, 2),
            "empty_keywords_count": empty_kw,
            "empty_keywords_pct": round(empty_kw / len(df_gold) * 100.0, 2),
            "popularity_ge_100_count": pop_ge_100,
            "popularity_ge_100_pct": round(pop_ge_100 / len(df_gold) * 100.0, 2),
        },
        "recommender": {
            "vocab_size": int(n_terms),
            "catalog_size": int(n_movies),
            "nnz": int(M.nnz),
            "density_pct": round(M.nnz / (n_movies * n_terms) * 100.0, 4),
            "csr_data_mib": round(csr_data_b / mib, 2),
            "csr_indices_mib": round(csr_indices_b / mib, 2),
            "csr_indptr_mib": round(csr_indptr_b / mib, 3),
            "csr_total_mib": round(csr_total_b / mib, 2),
            "csr_transpose_total_mib": round(csr_t_total_b / mib, 2),
            "serving_both_csr_mib": round((csr_total_b + csr_t_total_b) / mib, 2),
            "dense_nv_gib": round(dense_nv_b / gib, 2),
            "csr_vs_dense_nv_savings_pct": round((1.0 - csr_total_b / dense_nv_b) * 100.0, 2),
            "dense_nn_similarity_gib": round(dense_nn_b / gib, 2),
            "weights": {"similarity": 0.90, "rating": 0.08, "popularity": 0.02},
            "examples": {
                "furie_top2": [
                    {"title": r["title"], "year": r["release_year"], "sim": r["similarity_score"], "final": r["final_score"], "pop": round(r["popularity"], 2)}
                    for r in furie_recs
                ],
                "interstellar_top3": [
                    {"title": r["title"], "year": r["release_year"], "sim": r["similarity_score"], "final": r["final_score"]}
                    for r in interstellar_recs
                ],
                "inception_top3": [
                    {"title": r["title"], "year": r["release_year"], "sim": r["similarity_score"], "final": r["final_score"]}
                    for r in inception_recs
                ],
            },
        },
        "sentiment": {
            "variant_name": sent_metrics["variant_name"],
            "model_type": sent_metrics["model_type"],
            "pipeline_size_kb": sent_pipe_kb,
            "total_reviews_ge10_words": sent_metrics["total_reviews"],
            "train_samples_clean": train_n,
            "train_pos": n_pos_train,
            "train_neg": n_neg_train,
            "train_pos_pct": round(n_pos_train / train_n * 100.0, 1),
            "train_neg_pct": round(n_neg_train / train_n * 100.0, 1),
            "w_pos": w_pos,
            "w_neg": w_neg,
            "dropped_samples_train": sent_metrics["dropped_samples_train"],
            "dropped_samples_test": sent_metrics["dropped_samples_test"],
            "clean_test": clean_test,
            "full_test": full_test,
            "cv_5x3_variant_b_clean": cv_5x3["results"]["variant_b_clean"],
            "cv_5x3_all": cv_5x3["results"],
            "sla_guardrails": {
                "accuracy": 0.83,
                "balanced_accuracy": 0.79,
                "macro_f1": 0.78,
                "roc_auc": 0.89,
            },
            "negation_suite_20": {
                v: {
                    "correct": var_eval["holdout_variants"][v]["negation_suite_20"]["correct"],
                    "total": var_eval["holdout_variants"][v]["negation_suite_20"]["total"],
                    "mean_margin": var_eval["holdout_variants"][v]["negation_suite_20"]["mean_margin"],
                }
                for v in ("baseline", "variant_a", "variant_b")
            },
            "sentiment_scenarios_7": {
                v: {
                    "correct": var_eval["holdout_variants"][v]["sentiment_scenarios_7"]["correct"],
                    "total": var_eval["holdout_variants"][v]["sentiment_scenarios_7"]["total"],
                    "mean_margin": var_eval["holdout_variants"][v]["sentiment_scenarios_7"]["mean_margin"],
                }
                for v in ("baseline", "variant_a", "variant_b")
            },
        },
        "serving_latency": api_bench,
        "v2_product": {
            "duckdb_delta_benchmark": duckdb_bench,
            "movielens_eval": {
                "dataset": recsys_eval["dataset"],
                "canonical_source": {
                    "note": "Single canonical CI source per model so NDCG CI and HR CI always come from the same bootstrap run.",
                    "tests/baselines/recsys_eval.json": [
                        "random",
                        "most_popular",
                        "most_popular_train_only",
                        "tfidf_pure_last_item",
                        "tfidf_hybrid_090_008_002",
                        "tfidf_user_profile_pure_cosine",
                        "tfidf_user_profile_090_008_002",
                        "tfidf_user_profile_hybrid",
                        "profile_090_008_002_leak_free",
                        "profile_hybrid_leak_free",
                    ],
                    "tests/baselines/phase10_eval.json": [
                        "item_knn_last_item",
                        "item_knn_user_cf",
                        "profile_tmdb_logvc_bayes",
                    ],
                },
                "coverage": recsys_eval["coverage"],
                "selected_weights": recsys_eval["validation_weight_tuning"]["selected_weights"],
                "test_at_10": {
                    name: metrics["@10"]
                    for name, metrics in recsys_eval["test_results"].items()
                },
                "paired_bootstrap_1000": recsys_eval.get("paired_bootstrap_1000", {}),
                "phase10_item_knn_and_ablation": {
                    "protocol_ref": phase10_eval["protocol_ref"],
                    "item_knn_selected": phase10_eval["protocol_a_item_knn"]["selected_config"],
                    "tmdb_logvc_selected": phase10_eval["protocol_c_tmdb_logvc_bayes"]["selected_weights"],
                    "test_at_10": {
                        name: metrics["@10"]
                        for name, metrics in phase10_eval["test_results"].items()
                    },
                    "paired_bootstrap_at_10": {
                        pair: ks["@10"]
                        for pair, ks in phase10_eval["paired_bootstrap_1000"].items()
                    },
                },
            },
            "docker_production_stats": docker_stats,
        },
    }

    with open(FACTS_OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(facts, f, indent=2, ensure_ascii=False)
    print(f"Generated docs/facts.json ({os.path.getsize(FACTS_OUT_PATH)} bytes)")
    return facts


if __name__ == "__main__":
    build_facts()
