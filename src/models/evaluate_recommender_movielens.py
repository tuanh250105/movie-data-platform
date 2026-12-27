"""
Offline Recommender Evaluation on MovieLens (ml-latest-small) mapped via tmdbId.
Evaluates:
  - Random baseline
  - Most Popular baseline (vote_count)
  - TF-IDF Pure Content (1.00 / 0.00 / 0.00, last liked item)
  - TF-IDF Current Hybrid (0.90 / 0.08 / 0.02, last liked item)
  - TF-IDF User-Profile Hybrid (mean TF-IDF vector of liked train items; weights tuned ONLY on validation)

Metrics at K = 5, 10, 20:
  Precision@K, Recall@K, NDCG@K, HitRate@K, Catalog Coverage@K, Intra-List Diversity@K
With 200-resample bootstrap 95% confidence intervals on the held-out chronological test set.

License note: MovieLens ml-latest-small is downloaded from GroupLens for non-commercial
research/evaluation only and is NEVER committed or redistributed (data/external/ is gitignored).
"""

import os
import sys
import json
import math
import zipfile
import requests
import joblib
import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
EXTERNAL_DIR = os.path.join(PROJECT_ROOT, "data", "external")
ML_DIR = os.path.join(EXTERNAL_DIR, "ml-latest-small")
ML_URL = "https://files.grouplens.org/datasets/movielens/ml-latest-small.zip"
EVAL_OUT = os.path.join(PROJECT_ROOT, "tests", "baselines", "recsys_eval.json")
SPLIT_OUT = os.path.join(PROJECT_ROOT, "tests", "baselines", "recsys_split_meta.json")
DOC_OUT = os.path.join(PROJECT_ROOT, "docs", "movielens_license_and_eval.md")

RANDOM_SEED = 42
KS = (5, 10, 20)


def ensure_movielens() -> str:
    os.makedirs(EXTERNAL_DIR, exist_ok=True)
    ratings_csv = os.path.join(ML_DIR, "ratings.csv")
    if not os.path.exists(ratings_csv):
        zip_path = os.path.join(EXTERNAL_DIR, "ml-latest-small.zip")
        print(f"Downloading official MovieLens ml-latest-small from {ML_URL}...", flush=True)
        resp = requests.get(ML_URL, timeout=60)
        resp.raise_for_status()
        with open(zip_path, "wb") as f:
            f.write(resp.content)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(EXTERNAL_DIR)
        os.remove(zip_path)
    return ML_DIR


def dcg_at_k(hits: list) -> float:
    return sum((1.0 / math.log2(idx + 2)) for idx, h in enumerate(hits) if h)


def ndcg_at_k(rec_items: list, relevant_set: set, k: int) -> float:
    hits = [1 if it in relevant_set else 0 for it in rec_items[:k]]
    dcg = dcg_at_k(hits)
    ideal_hits = [1] * min(len(relevant_set), k)
    idcg = dcg_at_k(ideal_hits)
    return dcg / idcg if idcg > 0 else 0.0


def intra_list_diversity(rec_indices: list, M) -> float:
    if len(rec_indices) < 2:
        return 0.0
    sub = M[rec_indices]
    sim_mat = (sub @ sub.T).toarray()
    n = len(rec_indices)
    upper_sum = (np.sum(sim_mat) - np.trace(sim_mat)) / 2.0
    pairs = n * (n - 1) / 2.0
    avg_sim = upper_sum / pairs if pairs > 0 else 0.0
    return float(max(0.0, 1.0 - avg_sim))


def evaluate_predictions(user_recs: dict, user_gt: dict, M, total_matched_catalog: int, rng: np.random.Generator, n_boot: int = 1000, return_per_user: bool = False):
    users = sorted(user_recs.keys())
    out = {}
    per_user = {}
    for k in KS:
        precs, recs, ndcgs, hits, divs = [], [], [], [], []
        recommended_union = set()
        for u in users:
            pred_k = user_recs[u][:k]
            gt = user_gt[u]
            recommended_union.update(pred_k)
            n_hit = sum(1 for it in pred_k if it in gt)
            precs.append(n_hit / k)
            recs.append(n_hit / len(gt))
            ndcgs.append(ndcg_at_k(pred_k, gt, k))
            hits.append(1.0 if n_hit > 0 else 0.0)
            divs.append(intra_list_diversity(pred_k, M))

        precs_arr = np.array(precs)
        recs_arr = np.array(recs)
        ndcgs_arr = np.array(ndcgs)
        hits_arr = np.array(hits)

        def boot_ci(arr):
            n = len(arr)
            idx = rng.integers(0, n, size=(n_boot, n))
            means = arr[idx].mean(axis=1)
            return [round(float(np.percentile(means, 2.5)), 4), round(float(np.percentile(means, 97.5)), 4)]

        out[f"@{k}"] = {
            "precision": round(float(np.mean(precs_arr)), 4),
            "precision_ci95": boot_ci(precs_arr),
            "recall": round(float(np.mean(recs_arr)), 4),
            "recall_ci95": boot_ci(recs_arr),
            "ndcg": round(float(np.mean(ndcgs_arr)), 4),
            "ndcg_ci95": boot_ci(ndcgs_arr),
            "hit_rate": round(float(np.mean(hits_arr)), 4),
            "hit_rate_ci95": boot_ci(hits_arr),
            "catalog_coverage": round(len(recommended_union) / max(1, total_matched_catalog), 4),
            "intra_list_diversity": round(float(np.mean(divs)), 4),
        }
        per_user[f"@{k}"] = {
            "precision": precs_arr,
            "recall": recs_arr,
            "ndcg": ndcgs_arr,
            "hit_rate": hits_arr,
        }
    if return_per_user:
        return out, per_user
    return out


def paired_bootstrap_diff(arr_a: np.ndarray, arr_b: np.ndarray, rng: np.random.Generator, n_boot: int = 1000) -> dict:
    diff = arr_a - arr_b
    n = len(diff)
    idx = rng.integers(0, n, size=(n_boot, n))
    means = diff[idx].mean(axis=1)
    lo = float(np.percentile(means, 2.5))
    hi = float(np.percentile(means, 97.5))
    return {
        "mean_diff": round(float(np.mean(diff)), 4),
        "ci95": [round(lo, 4), round(hi, 4)],
        "ci_contains_zero": bool(lo <= 0.0 <= hi),
    }


def run_evaluation():
    ml_dir = ensure_movielens()
    readme_txt = ""
    readme_p = os.path.join(ml_dir, "README.txt")
    if os.path.exists(readme_p):
        with open(readme_p, "r", encoding="utf-8", errors="ignore") as f:
            readme_txt = f.read()

    df_links = pd.read_csv(os.path.join(ml_dir, "links.csv"))
    df_ratings = pd.read_csv(os.path.join(ml_dir, "ratings.csv"))

    # Load production recommender artifacts (read-only)
    tfidf_art = joblib.load(os.path.join(PROJECT_ROOT, "models", "recommender_tfidf.joblib"))
    df_idx = joblib.load(os.path.join(PROJECT_ROOT, "models", "recommender_index.joblib")).reset_index(drop=True)
    M = tfidf_art["tfidf_matrix"]
    M_T = M.T.tocsr()

    # Exclude media_type == 'tv' IDs from MovieLens movie-only join (C3 contamination guard)
    tv_ids_to_exclude = set()
    bronze_mm_p = os.path.join(PROJECT_ROOT, "data", "raw", "movies_metadata.parquet")
    if os.path.exists(bronze_mm_p):
        b_mm = pd.read_parquet(bronze_mm_p, columns=["id", "media_type"])
        tv_ids_to_exclude = set(b_mm[b_mm["media_type"] == "tv"]["id"].astype(int).tolist())

    tmdb_to_row = {
        int(row["id"]): int(i)
        for i, row in df_idx.iterrows()
        if int(row["id"]) not in tv_ids_to_exclude
    }

    df_links["tmdbId_num"] = pd.to_numeric(df_links["tmdbId"], errors="coerce")
    df_links = df_links.dropna(subset=["tmdbId_num"]).copy()
    df_links["tmdbId_int"] = df_links["tmdbId_num"].astype(int)
    ml_to_row = {
        int(r["movieId"]): tmdb_to_row[int(r["tmdbId_int"])]
        for _, r in df_links.iterrows()
        if int(r["tmdbId_int"]) in tmdb_to_row
    }

    total_ml_movies = int(df_ratings["movieId"].nunique())
    total_ml_ratings = int(len(df_ratings))

    df_ratings["row_idx"] = df_ratings["movieId"].map(ml_to_row)
    df_matched = df_ratings.dropna(subset=["row_idx"]).copy()
    df_matched["row_idx"] = df_matched["row_idx"].astype(int)

    matched_movies = int(df_matched["row_idx"].nunique())
    matched_ratings = int(len(df_matched))
    matched_row_pool = sorted(df_matched["row_idx"].unique().tolist())

    print(
        f"MovieLens coverage: {matched_movies}/{total_ml_movies} movies ({matched_movies/total_ml_movies*100:.1f}%) | "
        f"{matched_ratings}/{total_ml_ratings} ratings ({matched_ratings/total_ml_ratings*100:.1f}%)",
        flush=True,
    )

    # Positive interactions (rating >= 4.0), per-user chronological 60/20/20 split (users with >= 5 positives)
    df_pos = df_matched[df_matched["rating"] >= 4.0].sort_values(["userId", "timestamp"]).copy()
    train_by_user, val_by_user, test_by_user = {}, {}, {}
    train_seq_by_user = {}

    for uid, grp in df_pos.groupby("userId"):
        items = list(dict.fromkeys(grp["row_idx"].tolist()))
        if len(items) < 5:
            continue
        n = len(items)
        n_tr = max(2, int(n * 0.60))
        n_val = max(1, int(n * 0.20))
        tr_items = items[:n_tr]
        val_items = items[n_tr : n_tr + n_val]
        te_items = items[n_tr + n_val :]
        if not val_items or not te_items:
            continue
        uid_i = int(uid)
        train_seq_by_user[uid_i] = tr_items
        train_by_user[uid_i] = set(tr_items)
        val_by_user[uid_i] = set(val_items)
        test_by_user[uid_i] = set(te_items)

    eval_users = sorted(test_by_user.keys())
    print(f"Evaluated users (>=5 positive matched interactions, chronological 60/20/20): {len(eval_users)}", flush=True)

    # Precompute quality components over catalog
    vote_avg = df_idx["vote_average"].fillna(0.0).to_numpy(dtype=np.float64)
    pop = df_idx["popularity"].fillna(0.0).to_numpy(dtype=np.float64)
    vote_cnt = df_idx["vote_count"].fillna(0).to_numpy(dtype=np.float64)
    norm_rating = np.clip(vote_avg / 10.0, 0.0, 1.0)
    norm_pop = np.clip(pop / 100.0, 0.0, 1.0)

    # Candidate pool restricted to matched MovieLens catalog for fair offline ranking
    cand_mask = np.zeros(len(df_idx), dtype=bool)
    cand_mask[matched_row_pool] = True

    def top_k_from_scores(scores: np.ndarray, exclude_set: set, k: int = 20) -> list:
        s = scores.copy()
        s[~cand_mask] = -1e9
        for ex in exclude_set:
            s[ex] = -1e9
        part = np.argpartition(s, -k)[-k:]
        return part[np.argsort(s[part])[::-1]].tolist()

    # 1. Tune weights (w_sim, w_rating, w_pop) ONLY on Validation set for User-Profile Hybrid
    weight_grid = [
        (1.00, 0.00, 0.00),
        (0.95, 0.04, 0.01),
        (0.90, 0.08, 0.02),
        (0.85, 0.10, 0.05),
        (0.80, 0.12, 0.08),
    ]

    # Precompute user profile similarity vectors from train_by_user ONLY (zero leakage)
    user_profile_sims = {}
    user_last_sims = {}
    for u in eval_users:
        tr_list = train_seq_by_user[u]
        # Last liked item similarity
        user_last_sims[u] = M[tr_list[-1]].dot(M_T).toarray().ravel()
        # Mean TF-IDF profile vector (L2 normalized)
        prof = np.asarray(M[tr_list].mean(axis=0)).ravel()
        norm = np.linalg.norm(prof)
        if norm > 0:
            prof = prof / norm
        user_profile_sims[u] = M.dot(prof)

    rng = np.random.default_rng(RANDOM_SEED)
    val_tuning_results = []
    best_weights = (0.90, 0.08, 0.02)
    best_val_ndcg10 = -1.0

    for w_sim, w_rat, w_pop in weight_grid:
        q_vec = w_rat * norm_rating + w_pop * norm_pop
        val_recs = {
            u: top_k_from_scores(w_sim * user_profile_sims[u] + q_vec, train_by_user[u], k=20)
            for u in eval_users
        }
        val_metrics = evaluate_predictions(val_recs, val_by_user, M, matched_movies, rng, n_boot=50)
        ndcg10 = val_metrics["@10"]["ndcg"]
        val_tuning_results.append({
            "weights": {"sim": w_sim, "rating": w_rat, "pop": w_pop},
            "val_ndcg_at_10": ndcg10,
            "val_recall_at_10": val_metrics["@10"]["recall"],
        })
        if ndcg10 > best_val_ndcg10:
            best_val_ndcg10 = ndcg10
            best_weights = (w_sim, w_rat, w_pop)

    print(f"Best validation weights for User-Profile Hybrid: {best_weights} (val NDCG@10={best_val_ndcg10})", flush=True)

    # Build leak-free train-only popularity & Bayesian mean rating from MovieLens TRAIN interactions ONLY
    # (zero TMDb vote_average/popularity, zero val/test leakage!)
    train_pairs = set()
    for u in eval_users:
        for r_idx in train_by_user[u]:
            train_pairs.add((u, r_idx))
    df_ml_train_only = df_matched[
        df_matched.apply(lambda r: (int(r["userId"]), int(r["row_idx"])) in train_pairs, axis=1)
    ]
    global_tr_mean = float(df_ml_train_only["rating"].mean()) if len(df_ml_train_only) > 0 else 4.0
    tr_stats = df_ml_train_only.groupby("row_idx")["rating"].agg(["count", "mean"])
    n_cat = len(df_idx)
    tr_cnt_arr = np.zeros(n_cat, dtype=np.float64)
    tr_rat_arr = np.full(n_cat, global_tr_mean, dtype=np.float64)
    prior_m = 5.0
    for r_idx, row_st in tr_stats.iterrows():
        c = float(row_st["count"])
        tr_cnt_arr[int(r_idx)] = c
        tr_rat_arr[int(r_idx)] = (c * float(row_st["mean"]) + prior_m * global_tr_mean) / (c + prior_m)
    norm_tr_pop = np.log1p(tr_cnt_arr) / max(1e-9, float(np.log1p(tr_cnt_arr).max()))
    norm_tr_rat = np.clip(tr_rat_arr / 5.0, 0.0, 1.0)

    leak_free_grid = [
        (1.00, 0.00, 0.00),
        (0.90, 0.08, 0.02),
        (0.80, 0.12, 0.08),
        (0.70, 0.15, 0.15),
        (0.60, 0.20, 0.20),
        (0.50, 0.25, 0.25),
        (0.40, 0.30, 0.30),
        (0.30, 0.35, 0.35),
        (0.20, 0.40, 0.40),
    ]
    lf_val_results = []
    best_lf_weights = (0.90, 0.08, 0.02)
    best_lf_val_ndcg10 = -1.0
    for w_sim, w_rat, w_pop in leak_free_grid:
        q_lf = w_rat * norm_tr_rat + w_pop * norm_tr_pop
        val_recs_lf = {
            u: top_k_from_scores(w_sim * user_profile_sims[u] + q_lf, train_by_user[u], k=20)
            for u in eval_users
        }
        vm_lf = evaluate_predictions(val_recs_lf, val_by_user, M, matched_movies, rng, n_boot=50)
        ndcg10_lf = vm_lf["@10"]["ndcg"]
        lf_val_results.append({
            "weights": {"sim": w_sim, "train_rating": w_rat, "train_pop": w_pop},
            "val_ndcg_at_10": ndcg10_lf,
            "val_recall_at_10": vm_lf["@10"]["recall"],
        })
        if ndcg10_lf > best_lf_val_ndcg10:
            best_lf_val_ndcg10 = ndcg10_lf
            best_lf_weights = (w_sim, w_rat, w_pop)

    print(f"Best LEAK-FREE validation weights: {best_lf_weights} (val NDCG@10={best_lf_val_ndcg10})", flush=True)

    # 2. Final Evaluation on Held-Out Test Set (excluding train + val seen items)
    seen_tr_val = {u: train_by_user[u] | val_by_user[u] for u in eval_users}

    # Build recommendations for all 7 models on test set (including leakage-free ablation)
    pop_scores = vote_cnt.copy()
    recs_random = {}
    recs_pop = {}
    recs_pure_last = {}
    recs_hybrid_last = {}
    recs_profile_pure = {}
    recs_profile_prod = {}
    recs_profile_tuned = {}
    recs_pop_train_only = {}
    recs_profile_lf_prod = {}
    recs_profile_lf_tuned = {}

    q_curr = 0.08 * norm_rating + 0.02 * norm_pop
    q_tuned = best_weights[1] * norm_rating + best_weights[2] * norm_pop
    q_lf_prod = 0.08 * norm_tr_rat + 0.02 * norm_tr_pop
    q_lf_tuned = best_lf_weights[1] * norm_tr_rat + best_lf_weights[2] * norm_tr_pop

    for u in eval_users:
        excl = seen_tr_val[u]
        avail = [idx for idx in matched_row_pool if idx not in excl]
        recs_random[u] = rng.choice(avail, size=min(20, len(avail)), replace=False).tolist()
        recs_pop[u] = top_k_from_scores(pop_scores, excl, k=20)
        recs_pop_train_only[u] = top_k_from_scores(tr_cnt_arr, excl, k=20)
        recs_pure_last[u] = top_k_from_scores(user_last_sims[u], excl, k=20)
        recs_hybrid_last[u] = top_k_from_scores(0.90 * user_last_sims[u] + q_curr, excl, k=20)
        recs_profile_pure[u] = top_k_from_scores(user_profile_sims[u], excl, k=20)
        recs_profile_prod[u] = top_k_from_scores(0.90 * user_profile_sims[u] + q_curr, excl, k=20)
        recs_profile_tuned[u] = top_k_from_scores(best_weights[0] * user_profile_sims[u] + q_tuned, excl, k=20)
        recs_profile_lf_prod[u] = top_k_from_scores(0.90 * user_profile_sims[u] + q_lf_prod, excl, k=20)
        recs_profile_lf_tuned[u] = top_k_from_scores(best_lf_weights[0] * user_profile_sims[u] + q_lf_tuned, excl, k=20)

    all_recs = {
        "random": recs_random,
        "most_popular": recs_pop,
        "most_popular_train_only": recs_pop_train_only,
        "tfidf_pure_last_item": recs_pure_last,
        "tfidf_hybrid_090_008_002": recs_hybrid_last,
        "tfidf_user_profile_pure_cosine": recs_profile_pure,
        "tfidf_user_profile_090_008_002": recs_profile_prod,
        "tfidf_user_profile_hybrid": recs_profile_tuned,
        "profile_090_008_002_leak_free": recs_profile_lf_prod,
        "profile_hybrid_leak_free": recs_profile_lf_tuned,
    }

    models_test_eval = {}
    per_user_eval = {}
    for name, rdict in all_recs.items():
        m_out, pu_out = evaluate_predictions(rdict, test_by_user, M, matched_movies, rng, n_boot=1000, return_per_user=True)
        models_test_eval[name] = m_out
        per_user_eval[name] = pu_out

    # Paired bootstrap on per-user differences (1,000 resamples)
    paired_pairs = [
        ("tfidf_user_profile_hybrid", "most_popular"),
        ("tfidf_user_profile_hybrid", "tfidf_pure_last_item"),
        ("tfidf_user_profile_hybrid", "tfidf_hybrid_090_008_002"),
        ("tfidf_user_profile_pure_cosine", "most_popular"),
        ("tfidf_user_profile_hybrid", "tfidf_user_profile_pure_cosine"),
        ("profile_hybrid_leak_free", "profile_090_008_002_leak_free"),
        ("profile_hybrid_leak_free", "most_popular"),
        ("profile_hybrid_leak_free", "most_popular_train_only"),
        ("profile_hybrid_leak_free", "tfidf_user_profile_pure_cosine"),
    ]
    paired_bootstrap = {}
    for a_name, b_name in paired_pairs:
        key = f"{a_name}__minus__{b_name}"
        paired_bootstrap[key] = {}
        for k in KS:
            kk = f"@{k}"
            paired_bootstrap[key][kk] = {
                metric: paired_bootstrap_diff(per_user_eval[a_name][kk][metric], per_user_eval[b_name][kk][metric], rng, n_boot=1000)
                for metric in ("ndcg", "hit_rate", "precision")
            }

    for name, m in models_test_eval.items():
        m10 = m["@10"]
        print(
            f"  {name:32s} | P@10={m10['precision']:.4f} R@10={m10['recall']:.4f} "
            f"NDCG@10={m10['ndcg']:.4f} {m10['ndcg_ci95']} HR@10={m10['hit_rate']:.4f} {m10['hit_rate_ci95']} "
            f"Cov@10={m10['catalog_coverage']:.4f} Div@10={m10['intra_list_diversity']:.4f}",
            flush=True,
        )

    # Save split metadata & evaluation JSON
    split_meta = {
        "dataset": "MovieLens ml-latest-small (GroupLens)",
        "random_seed": RANDOM_SEED,
        "positive_threshold": 4.0,
        "split_protocol": "Per-user chronological 60% train / 20% validation / 20% test (users with >= 5 matched positive ratings)",
        "evaluated_users_count": len(eval_users),
        "evaluated_user_ids": eval_users,
    }
    with open(SPLIT_OUT, "w", encoding="utf-8") as f:
        json.dump(split_meta, f, indent=2)

    payload = {
        "dataset": "MovieLens ml-latest-small",
        "license_summary": "Non-commercial research and educational use only (GroupLens Research); dataset is NOT committed or redistributed.",
        "coverage": {
            "movielens_total_movies": total_ml_movies,
            "movielens_matched_movies": matched_movies,
            "movie_coverage_pct": round(matched_movies / total_ml_movies * 100.0, 2),
            "movielens_total_ratings": total_ml_ratings,
            "movielens_matched_ratings": matched_ratings,
            "rating_coverage_pct": round(matched_ratings / total_ml_ratings * 100.0, 2),
            "evaluated_users": len(eval_users),
            "intersection_bias_note": (
                "Evaluation is restricted to movies present in both MovieLens ml-latest-small and our "
                "TMDb catalog; older niche titles not in our popularity-filtered catalog are excluded."
            ),
        },
        "validation_weight_tuning": {
            "grid_results": val_tuning_results,
            "selected_weights": {"sim": best_weights[0], "rating": best_weights[1], "pop": best_weights[2]},
            "tuning_note": "Weights were tuned ONLY on the chronological validation split; production /api/recommend/<id> remains at (0.90, 0.08, 0.02) pending user decision.",
        },
        "leakage_ablation_note": (
            "TMDb vote_average and popularity are current snapshots (post-split temporal leakage risk). "
            "tfidf_pure_last_item and tfidf_user_profile_pure_cosine exclude both fields (w_sim=1.0, w_rating=0.0, w_pop=0.0)."
        ),
        "leak_free_train_only_tuning": {
            "grid_results": lf_val_results,
            "selected_weights": {
                "sim": best_lf_weights[0],
                "train_rating": best_lf_weights[1],
                "train_pop": best_lf_weights[2],
            },
            "note": "Popularity (log1p count) and Bayesian mean rating (m=5) computed strictly from MovieLens TRAIN interactions only (zero TMDb snapshot, zero val/test leakage).",
        },
        "test_results": models_test_eval,
        "paired_bootstrap_1000": paired_bootstrap,
    }
    with open(EVAL_OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)

    # Write MovieLens license & evaluation summary doc
    doc_lines = [
        "# Đánh giá Ngoại tuyến Hệ thống Gợi ý bằng MovieLens (Pha 2)",
        "",
        "## 1. Điều khoản sử dụng dữ liệu MovieLens",
        "- **Nguồn chính thức**: GroupLens Research (`ml-latest-small`, tải từ `https://files.grouplens.org/datasets/movielens/ml-latest-small.zip`).",
        "- **Phạm vi giấy phép**: Chỉ sử dụng cho mục đích **nghiên cứu và giáo dục phi thương mại**; **không** phân phối lại dữ liệu gốc, **không** commit vào repository (`data/external/` đã được chặn trong `.gitignore`).",
        "",
        "## 2. Độ phủ khớp nối (`tmdbId`) & Thiên kiến phần giao",
        f"- Phim khớp được: **{matched_movies:,} / {total_ml_movies:,}** ({matched_movies/total_ml_movies*100:.2f}%).",
        f"- Lượt đánh giá khớp được: **{matched_ratings:,} / {total_ml_ratings:,}** ({matched_ratings/total_ml_ratings*100:.2f}%).",
        f"- Số người dùng đánh giá (>= 5 tương tác dương `rating >= 4.0`, chia theo thời gian 60/20/20): **{len(eval_users)}** người dùng.",
        "- *Thiên kiến phần giao (Intersection Bias)*: Tập đánh giá chỉ xét các phim xuất hiện đồng thời trong MovieLens và kho 15.871 phim TMDb (nghiêng về phim phổ biến/được chấm điểm nhiều hơn).",
        "",
        "## 3. Kết quả trên tập Test theo thời gian (K = 10, Bootstrap 95% CI 200 lần)",
        "",
        "| Mô hình | Precision@10 | Recall@10 | NDCG@10 (95% CI) | HitRate@10 | Coverage@10 | Diversity@10 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for name, m in models_test_eval.items():
        m10 = m["@10"]
        ci = m10["ndcg_ci95"]
        doc_lines.append(
            f"| `{name}` | {m10['precision']:.4f} | {m10['recall']:.4f} | "
            f"**{m10['ndcg']:.4f}** `[{ci[0]:.4f}, {ci[1]:.4f}]` | {m10['hit_rate']:.4f} | "
            f"{m10['catalog_coverage']:.4f} | {m10['intra_list_diversity']:.4f} |"
        )
    doc_lines += [
        "",
        f"- **Trọng số tối ưu chọn trên tập Validation** cho `tfidf_user_profile_hybrid`: `sim={best_weights[0]}, rating={best_weights[1]}, pop={best_weights[2]}` (val NDCG@10 = `{best_val_ndcg10:.4f}`).",
        "- Chi tiết đầy đủ tại `K = 5, 10, 20` lưu trong `tests/baselines/recsys_eval.json`.",
    ]
    with open(DOC_OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(doc_lines) + "\n")
    print(f"Saved MovieLens evaluation to {EVAL_OUT} and {DOC_OUT}")


if __name__ == "__main__":
    run_evaluation()
