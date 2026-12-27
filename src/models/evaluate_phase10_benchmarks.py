"""
Phase 10 Offline Benchmarks (executed strictly per pre-registered docs/eval_protocols_phase10.md):
  - Protocol A (Item 5): Item-kNN Collaborative Filtering reference (train-only binary matrix,
    shrinkage cosine tuned ONLY on validation, evaluated once on held-out test with paired bootstrap).
  - Protocol B (Item 6): Narrowed Co-Liked similarity benchmark for item-to-item (/api/recommend/<id>),
    comparing tfidf_hybrid_090_008_002, tfidf_pure_last_item, item_knn_last_item,
    most_popular_train_only, and random; plus descriptive-only Genre/Director overlap@10.
  - Protocol C (Item 4): Deployable TMDb quality ablation using log1p(vote_count) + Bayesian
    vote_average (prior m=50), tuned ONLY on validation, evaluated once on test with paired bootstrap
    against most_popular_train_only (does NOT change production weights).
"""

import json
import os
import sys
import joblib
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MODELS_SRC = os.path.join(PROJECT_ROOT, "src", "models")
if MODELS_SRC not in sys.path:
    sys.path.insert(0, MODELS_SRC)

from evaluate_recommender_movielens import (
    ensure_movielens,
    evaluate_predictions,
    paired_bootstrap_diff,
    RANDOM_SEED,
    KS,
)

OUT_PATH = os.path.join(PROJECT_ROOT, "tests", "baselines", "phase10_eval.json")


def _build_item_knn_sim(R_train: csr_matrix, shrink: float, k_neighbors: int | None) -> csr_matrix:
    """Computes shrunk item-item cosine similarity strictly from train binary user-item matrix R_train."""
    # Co-occurrence matrix C = R^T R (items x items)
    C = (R_train.T @ R_train).tocsr().astype(np.float64)
    C.setdiag(0.0)
    C.eliminate_zeros()

    item_counts = np.asarray(R_train.sum(axis=0)).ravel().astype(np.float64)
    inv_sqrt = np.where(item_counts > 0, 1.0 / np.sqrt(item_counts), 0.0)

    # Apply shrinkage: (c / (c + shrink)) * (c / sqrt(n_i * n_j))
    C = C.tocoo()
    denom_norm = inv_sqrt[C.row] * inv_sqrt[C.col]
    shrink_factor = C.data / (C.data + float(shrink)) if shrink > 0 else np.ones_like(C.data)
    sim_vals = shrink_factor * (C.data * denom_norm)
    S = csr_matrix((sim_vals, (C.row, C.col)), shape=C.shape, dtype=np.float64)

    if k_neighbors is not None:
        # Keep top-k neighbors per row
        rows, cols, data = [], [], []
        for i in range(S.shape[0]):
            start, end = S.indptr[i], S.indptr[i + 1]
            if end - start == 0:
                continue
            r_cols = S.indices[start:end]
            r_vals = S.data[start:end]
            if len(r_vals) > k_neighbors:
                top_p = np.argpartition(r_vals, -k_neighbors)[-k_neighbors:]
                r_cols = r_cols[top_p]
                r_vals = r_vals[top_p]
            rows.extend([i] * len(r_cols))
            cols.extend(r_cols.tolist())
            data.extend(r_vals.tolist())
        S = csr_matrix((data, (rows, cols)), shape=C.shape, dtype=np.float64)
    return S


def _genre_director_overlap(seed_idx: int, rec_indices: list, genres_sets: list, directors: list) -> tuple[float, float]:
    sg = genres_sets[seed_idx]
    sd = directors[seed_idx]
    g_hits, d_hits = [], []
    for idx in rec_indices:
        g_hits.append(1.0 if (sg and (sg & genres_sets[idx])) else 0.0)
        d_hits.append(1.0 if (sd and sd == directors[idx]) else 0.0)
    return (float(np.mean(g_hits)) if g_hits else 0.0, float(np.mean(d_hits)) if d_hits else 0.0)


def main():
    ml_dir = ensure_movielens()
    ml_files = sorted(os.listdir(ml_dir))
    has_tag_genome = any("genome" in f.lower() for f in ml_files)

    df_links = pd.read_csv(os.path.join(ml_dir, "links.csv"))
    df_ratings = pd.read_csv(os.path.join(ml_dir, "ratings.csv"))

    tfidf_art = joblib.load(os.path.join(PROJECT_ROOT, "models", "recommender_tfidf.joblib"))
    df_idx = joblib.load(os.path.join(PROJECT_ROOT, "models", "recommender_index.joblib")).reset_index(drop=True)
    M = tfidf_art["tfidf_matrix"]
    M_T = M.T.tocsr()
    n_cat = len(df_idx)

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
    ml_to_row = {
        int(r["movieId"]): tmdb_to_row[int(r["tmdbId_num"])]
        for _, r in df_links.iterrows()
        if int(r["tmdbId_num"]) in tmdb_to_row
    }

    df_ratings["row_idx"] = df_ratings["movieId"].map(ml_to_row)
    df_matched = df_ratings.dropna(subset=["row_idx"]).copy()
    df_matched["row_idx"] = df_matched["row_idx"].astype(int)
    matched_row_pool = sorted(df_matched["row_idx"].unique().tolist())
    matched_movies = len(matched_row_pool)

    # Identical chronological 60/20/20 split (users with >=5 positive ratings >= 4.0)
    df_pos = df_matched[df_matched["rating"] >= 4.0].sort_values(["userId", "timestamp"]).copy()
    train_seq_by_user, train_by_user, val_by_user, test_by_user = {}, {}, {}, {}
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
        u = int(uid)
        train_seq_by_user[u] = tr_items
        train_by_user[u] = set(tr_items)
        val_by_user[u] = set(val_items)
        test_by_user[u] = set(te_items)

    eval_users = sorted(test_by_user.keys())
    seen_tr_val = {u: train_by_user[u] | val_by_user[u] for u in eval_users}
    cand_mask = np.zeros(n_cat, dtype=bool)
    cand_mask[matched_row_pool] = True

    def top_k_from_scores(scores: np.ndarray, exclude_set: set, k: int = 20) -> list:
        s = scores.copy()
        s[~cand_mask] = -1e9
        for ex in exclude_set:
            s[ex] = -1e9
        part = np.argpartition(s, -k)[-k:]
        return part[np.argsort(s[part])[::-1]].tolist()

    rng = np.random.default_rng(RANDOM_SEED)

    # Precompute TF-IDF user profiles & last-item sims
    user_profile_sims, user_last_sims = {}, {}
    for u in eval_users:
        tr_list = train_seq_by_user[u]
        user_last_sims[u] = M[tr_list[-1]].dot(M_T).toarray().ravel()
        prof = np.asarray(M[tr_list].mean(axis=0)).ravel()
        nrm = np.linalg.norm(prof)
        if nrm > 0:
            prof = prof / nrm
        user_profile_sims[u] = M.dot(prof)

    # Train-only MovieLens counts & Bayesian ratings (for leak-free baselines)
    train_pairs = {(u, idx) for u in eval_users for idx in train_by_user[u]}
    df_ml_train = df_matched[df_matched.apply(lambda r: (int(r["userId"]), int(r["row_idx"])) in train_pairs, axis=1)]
    global_tr_mean = float(df_ml_train["rating"].mean())
    tr_stats = df_ml_train.groupby("row_idx")["rating"].agg(["count", "mean"])
    tr_cnt_arr = np.zeros(n_cat, dtype=np.float64)
    tr_rat_arr = np.full(n_cat, global_tr_mean, dtype=np.float64)
    for r_idx, row_st in tr_stats.iterrows():
        c = float(row_st["count"])
        tr_cnt_arr[int(r_idx)] = c
        tr_rat_arr[int(r_idx)] = (c * float(row_st["mean"]) + 5.0 * global_tr_mean) / (c + 5.0)
    norm_tr_pop = np.log1p(tr_cnt_arr) / max(1e-9, float(np.log1p(tr_cnt_arr).max()))
    norm_tr_rat = np.clip(tr_rat_arr / 5.0, 0.0, 1.0)

    # ------------------------------------------------------------------
    # PROTOCOL A: Item-kNN Collaborative Filtering (train-only, shrink & k tuned ONLY on val)
    # ------------------------------------------------------------------
    u_to_pos = {u: i for i, u in enumerate(eval_users)}
    r_rows, r_cols = [], []
    for u in eval_users:
        ui = u_to_pos[u]
        for it in train_by_user[u]:
            r_rows.append(ui)
            r_cols.append(it)
    R_train = csr_matrix((np.ones(len(r_rows), dtype=np.float64), (r_rows, r_cols)), shape=(len(eval_users), n_cat))

    iknn_grid_results = []
    best_iknn_cfg = (10, 50)
    best_iknn_val = -1.0
    for shrink in (0, 5, 10, 20, 50, 100):
        for k_nb in (20, 50, 100, None):
            S = _build_item_knn_sim(R_train, shrink=shrink, k_neighbors=k_nb)
            scores_mat = (R_train @ S).toarray()
            val_recs = {
                u: top_k_from_scores(scores_mat[u_to_pos[u]], train_by_user[u], k=20)
                for u in eval_users
            }
            vm = evaluate_predictions(val_recs, val_by_user, M, matched_movies, rng, n_boot=50)
            nd10 = vm["@10"]["ndcg"]
            iknn_grid_results.append({
                "shrink": shrink,
                "k_neighbors": k_nb if k_nb is not None else "all",
                "val_ndcg_at_10": nd10,
                "val_hr_at_10": vm["@10"]["hit_rate"],
            })
            if nd10 > best_iknn_val:
                best_iknn_val = nd10
                best_iknn_cfg = (shrink, k_nb)

    print(f"[Protocol A] Best Item-kNN on val: shrink={best_iknn_cfg[0]}, k_neighbors={best_iknn_cfg[1]} (val NDCG@10={best_iknn_val})", flush=True)
    S_best = _build_item_knn_sim(R_train, shrink=best_iknn_cfg[0], k_neighbors=best_iknn_cfg[1])
    iknn_user_scores = (R_train @ S_best).toarray()

    # ------------------------------------------------------------------
    # PROTOCOL C: Deployable TMDb log1p(vote_count) + Bayesian vote_average ablation (m=50)
    # ------------------------------------------------------------------
    vote_avg = df_idx["vote_average"].fillna(0.0).to_numpy(dtype=np.float64)
    vote_cnt = df_idx["vote_count"].fillna(0.0).to_numpy(dtype=np.float64)
    pop = df_idx["popularity"].fillna(0.0).to_numpy(dtype=np.float64)
    norm_rating_old = np.clip(vote_avg / 10.0, 0.0, 1.0)
    norm_pop_old = np.clip(pop / 100.0, 0.0, 1.0)

    # Bayesian TMDb rating (prior m=50, global mean over rated movies)
    valid_r = vote_cnt > 0
    tmdb_global_mean = float(np.average(vote_avg[valid_r], weights=vote_cnt[valid_r])) if valid_r.any() else 6.5
    tmdb_bayes_rating = (vote_cnt * vote_avg + 50.0 * tmdb_global_mean) / (vote_cnt + 50.0)
    norm_tmdb_bayes = np.clip(tmdb_bayes_rating / 10.0, 0.0, 1.0)
    norm_tmdb_logvc = np.log1p(vote_cnt) / max(1e-9, float(np.log1p(vote_cnt).max()))

    weight_grid = [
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
    tmdb_ablation_grid = []
    best_tmdb_w = (0.90, 0.08, 0.02)
    best_tmdb_val = -1.0
    for w_sim, w_rat, w_pop in weight_grid:
        q_t = w_rat * norm_tmdb_bayes + w_pop * norm_tmdb_logvc
        v_recs = {
            u: top_k_from_scores(w_sim * user_profile_sims[u] + q_t, train_by_user[u], k=20)
            for u in eval_users
        }
        vm = evaluate_predictions(v_recs, val_by_user, M, matched_movies, rng, n_boot=50)
        nd10 = vm["@10"]["ndcg"]
        tmdb_ablation_grid.append({
            "weights": {"sim": w_sim, "tmdb_bayes_rating": w_rat, "tmdb_log1p_votecount": w_pop},
            "val_ndcg_at_10": nd10,
            "val_hr_at_10": vm["@10"]["hit_rate"],
        })
        if nd10 > best_tmdb_val:
            best_tmdb_val = nd10
            best_tmdb_w = (w_sim, w_rat, w_pop)

    print(f"[Protocol C] Best TMDb log1p(vote_count)+Bayesian on val: {best_tmdb_w} (val NDCG@10={best_tmdb_val})", flush=True)

    # ------------------------------------------------------------------
    # HELD-OUT TEST EVALUATION (Protocols A, B, C together on exact same test split)
    # ------------------------------------------------------------------
    q_prod = 0.08 * norm_rating_old + 0.02 * norm_pop_old
    q_lf_best = 0.20 * norm_tr_rat + 0.20 * norm_tr_pop
    q_tmdb_best = best_tmdb_w[1] * norm_tmdb_bayes + best_tmdb_w[2] * norm_tmdb_logvc

    recs = {
        "random": {},
        "most_popular_train_only": {},
        "tfidf_pure_last_item": {},
        "tfidf_hybrid_090_008_002": {},
        "item_knn_last_item": {},
        "tfidf_user_profile_pure_cosine": {},
        "profile_hybrid_leak_free": {},
        "profile_tmdb_logvc_bayes": {},
        "item_knn_user_cf": {},
    }

    for u in eval_users:
        excl = seen_tr_val[u]
        avail = [idx for idx in matched_row_pool if idx not in excl]
        seed_idx = train_seq_by_user[u][-1]

        recs["random"][u] = rng.choice(avail, size=min(20, len(avail)), replace=False).tolist()
        recs["most_popular_train_only"][u] = top_k_from_scores(tr_cnt_arr, excl, k=20)
        recs["tfidf_pure_last_item"][u] = top_k_from_scores(user_last_sims[u], excl, k=20)
        recs["tfidf_hybrid_090_008_002"][u] = top_k_from_scores(0.90 * user_last_sims[u] + q_prod, excl, k=20)
        recs["item_knn_last_item"][u] = top_k_from_scores(S_best[seed_idx].toarray().ravel(), excl, k=20)
        recs["tfidf_user_profile_pure_cosine"][u] = top_k_from_scores(user_profile_sims[u], excl, k=20)
        recs["profile_hybrid_leak_free"][u] = top_k_from_scores(0.60 * user_profile_sims[u] + q_lf_best, excl, k=20)
        recs["profile_tmdb_logvc_bayes"][u] = top_k_from_scores(best_tmdb_w[0] * user_profile_sims[u] + q_tmdb_best, excl, k=20)
        recs["item_knn_user_cf"][u] = top_k_from_scores(iknn_user_scores[u_to_pos[u]], excl, k=20)

    test_eval, per_user = {}, {}
    for name, rdict in recs.items():
        m_out, pu_out = evaluate_predictions(rdict, test_by_user, M, matched_movies, rng, n_boot=1000, return_per_user=True)
        test_eval[name] = m_out
        per_user[name] = pu_out

    # Paired bootstrap comparisons (1,000 resamples)
    pairs = [
        ("item_knn_user_cf", "most_popular_train_only"),
        ("item_knn_user_cf", "profile_hybrid_leak_free"),
        ("item_knn_user_cf", "tfidf_user_profile_pure_cosine"),
        ("profile_tmdb_logvc_bayes", "most_popular_train_only"),
        ("profile_tmdb_logvc_bayes", "tfidf_user_profile_pure_cosine"),
        ("item_knn_last_item", "tfidf_hybrid_090_008_002"),
        ("tfidf_hybrid_090_008_002", "tfidf_pure_last_item"),
        ("tfidf_hybrid_090_008_002", "most_popular_train_only"),
    ]
    paired = {}
    for a, b in pairs:
        key = f"{a}__minus__{b}"
        paired[key] = {}
        for k in KS:
            kk = f"@{k}"
            paired[key][kk] = {
                met: paired_bootstrap_diff(per_user[a][kk][met], per_user[b][kk][met], rng, n_boot=1000)
                for met in ("ndcg", "hit_rate", "precision")
            }

    # Descriptive-only Genre & Director overlap@10 for item-to-item methods (NOT quality proof)
    genres_sets = [
        {g.strip().lower() for g in str(val).split(",") if g.strip()} if pd.notna(val) else set()
        for val in df_idx["genres_clean"]
    ]
    directors = [
        str(val).strip().lower() if pd.notna(val) else ""
        for val in df_idx["director_clean"]
    ]
    descriptive_overlap_at_10 = {}
    for name in ("tfidf_hybrid_090_008_002", "tfidf_pure_last_item", "item_knn_last_item", "most_popular_train_only", "random"):
        g_list, d_list = [], []
        for u in eval_users:
            g_ov, d_ov = _genre_director_overlap(train_seq_by_user[u][-1], recs[name][u][:10], genres_sets, directors)
            g_list.append(g_ov)
            d_list.append(d_ov)
        descriptive_overlap_at_10[name] = {
            "genre_overlap_at_10_descriptive": round(float(np.mean(g_list)), 4),
            "director_match_at_10_descriptive": round(float(np.mean(d_list)), 4),
        }

    out = {
        "protocol_ref": "docs/eval_protocols_phase10.md (committed before execution)",
        "ml_latest_small_files": ml_files,
        "has_tag_genome": has_tag_genome,
        "evaluated_users": len(eval_users),
        "protocol_a_item_knn": {
            "validation_grid": iknn_grid_results,
            "selected_config": {"shrink": best_iknn_cfg[0], "k_neighbors": best_iknn_cfg[1] if best_iknn_cfg[1] is not None else "all"},
            "val_ndcg_at_10": best_iknn_val,
        },
        "protocol_c_tmdb_logvc_bayes": {
            "validation_grid": tmdb_ablation_grid,
            "selected_weights": {"sim": best_tmdb_w[0], "tmdb_bayes_rating": best_tmdb_w[1], "tmdb_log1p_votecount": best_tmdb_w[2]},
            "val_ndcg_at_10": best_tmdb_val,
            "leakage_warning": "TMDb vote_count and vote_average are cumulative snapshots up to today (post-split temporal leakage remains).",
        },
        "protocol_b_co_liked_descriptive_overlap_at_10": descriptive_overlap_at_10,
        "test_results": test_eval,
        "paired_bootstrap_1000": paired,
    }
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)

    print("\n=== PHASE 10 TEST RESULTS (@10) ===")
    for name, m in test_eval.items():
        v = m["@10"]
        print(
            f"  {name:32s} | P={v['precision']:.4f} R={v['recall']:.4f} "
            f"NDCG={v['ndcg']:.4f}{v['ndcg_ci95']} HR={v['hit_rate']:.4f}{v['hit_rate_ci95']} "
            f"Cov={v['catalog_coverage']:.4f} Div={v['intra_list_diversity']:.4f}",
            flush=True,
        )
    print("\n=== PHASE 10 PAIRED BOOTSTRAP (@10) ===")
    for pair, ks in paired.items():
        n = ks["@10"]["ndcg"]
        h = ks["@10"]["hit_rate"]
        print(f"  {pair:58s} | dNDCG={n['mean_diff']:+.4f} {n['ci95']} zero={n['ci_contains_zero']} | dHR={h['mean_diff']:+.4f} {h['ci95']} zero={h['ci_contains_zero']}")
    print("\n=== DESCRIPTIVE OVERLAP @10 (NOT quality proof) ===")
    print(json.dumps(descriptive_overlap_at_10, indent=2))
    print(f"\nSaved Phase 10 evaluation to {OUT_PATH}")


if __name__ == "__main__":
    main()
