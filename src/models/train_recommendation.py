"""
Content-Based Movie Recommendation Engine Training Script.
Trains TF-IDF Vectorizer on Gold Layer Metadata Soup and implements
real-time sparse cosine similarity retrieval with quality re-ranking.
Outputs: models/recommender_tfidf.joblib & models/recommender_index.joblib
"""

import os
import re
import time
import joblib
import numpy as np
import pandas as pd
from scipy.sparse import hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
GOLD_DIR = os.getenv("GOLD_DIR", os.path.join(PROJECT_ROOT, "data", "gold"))
MODELS_DIR = os.getenv("MODELS_DIR", os.path.join(PROJECT_ROOT, "models"))

os.makedirs(MODELS_DIR, exist_ok=True)

# Explicit task-specific weight configurations (separated by problem type):
# - Item-to-item ("similar movies", /api/recommend/<id>): preserves baseline v1.0 content focus
ITEM_TO_ITEM_WEIGHTS = (0.90, 0.08, 0.02)
# - Personal ("for you", /api/recommend/personal): TMDb Bayesian vote_average + log1p(vote_count),
#   selected on MovieLens validation split (accuracy equivalent to most_popular_train_only;
#   see docs/LIMITATIONS.md for cumulative vote_count temporal leakage caveat).
PERSONAL_HYBRID_WEIGHTS = (0.50, 0.25, 0.25)
PERSONAL_BAYES_PRIOR_M = 50.0
# M2 Hybrid Dense Semantic + M1 Multi-Field CSR blending weight (validated on MovieLens @10)
DENSE_HYBRID_ALPHA = 0.25


class MovieRecommender:
    def __init__(self, vectorizer=None, tfidf_matrix=None, movies_df=None, dense_embeddings=None, dense_alpha: float = DENSE_HYBRID_ALPHA):
        self.vectorizer = vectorizer
        self.tfidf_matrix = tfidf_matrix
        self._tfidf_T = tfidf_matrix.T.tocsr() if tfidf_matrix is not None else None
        self._dense_f32 = None
        self._dense_alpha = 0.0
        self._quality = None
        self._personal_bayes_rating = None
        self._personal_log_votecount = None
        if movies_df is not None:
            self.movies_df = movies_df.reset_index(drop=True)
            if dense_embeddings is not None and len(dense_embeddings) == len(self.movies_df):
                self._dense_f32 = np.ascontiguousarray(dense_embeddings, dtype=np.float32)
                self._dense_alpha = float(dense_alpha)
            self._build_indices()
            vote_avg = self.movies_df["vote_average"].fillna(0.0).to_numpy(dtype=np.float64)
            vote_cnt = self.movies_df["vote_count"].fillna(0.0).to_numpy(dtype=np.float64)
            pop = self.movies_df["popularity"].fillna(0.0).to_numpy(dtype=np.float64)

            # Personal hybrid quality components: Bayesian TMDb rating (m=50) + normalized log1p(vote_count)
            valid_r = vote_cnt > 0
            global_mean = float(np.average(vote_avg[valid_r], weights=vote_cnt[valid_r])) if valid_r.any() else 6.5
            bayes_rat = (vote_cnt * vote_avg + PERSONAL_BAYES_PRIOR_M * global_mean) / (vote_cnt + PERSONAL_BAYES_PRIOR_M)
            self._personal_bayes_rating = np.clip(bayes_rat / 10.0, 0.0, 1.0)
            log_vc = np.log1p(vote_cnt)
            max_log_vc = float(log_vc.max()) if len(log_vc) > 0 else 1.0
            self._personal_log_votecount = log_vc / max(1e-9, max_log_vc)

            # M1 Item-to-item quality vector: Bayesian rating + log1p(vote_count) (eliminates popularity/100 saturation)
            self._quality = (
                ITEM_TO_ITEM_WEIGHTS[1] * self._personal_bayes_rating
                + ITEM_TO_ITEM_WEIGHTS[2] * self._personal_log_votecount
            )

            # M1 precomputed genre/tone masks (< 0.1 ms per query) to eliminate sub-genre tone blindness
            genres_l = self.movies_df["genres_clean"].fillna("").astype(str).str.lower()
            self._is_anim = genres_l.str.contains("animation", regex=False).to_numpy()
            self._is_fam = genres_l.str.contains("family", regex=False).to_numpy()
            self._is_com = genres_l.str.contains("comedy", regex=False).to_numpy()
            self._is_act_crime = genres_l.str.contains("action|crime|thriller", regex=True).to_numpy()
            self._is_serious = genres_l.str.contains(
                "drama|thriller|crime|science fiction|sci-fi|war|history|mystery|horror", regex=True
            ).to_numpy()
        else:
            self.movies_df = None

    def _build_indices(self):
        self.id_to_idx = {int(row["id"]): idx for idx, row in self.movies_df.iterrows()}
        # For duplicate movie titles, prioritize the most prominent title by vote_count
        self.title_to_idx = {}
        sorted_indices = self.movies_df.sort_values(by="vote_count", ascending=False).index
        for idx in sorted_indices:
            title_key = str(self.movies_df.loc[idx, "title"]).lower().strip()
            if title_key not in self.title_to_idx:
                self.title_to_idx[title_key] = idx

    def find_movie_index(self, query):
        """
        Finds row index by movieId (for int/np.integer, excluding bool),
        or for str: exact title match first, then numeric ID if all digits,
        finally substring fallback.
        """
        if isinstance(query, (int, np.integer)) and not isinstance(query, bool):
            return self.id_to_idx.get(int(query))

        if isinstance(query, str):
            q_clean = query.lower().strip()
            if not q_clean:
                return None
            if q_clean in self.title_to_idx:
                return self.title_to_idx[q_clean]
            if q_clean.isdigit():
                return self.id_to_idx.get(int(q_clean))
            # Substring search fallback
            for title, idx in self.title_to_idx.items():
                if q_clean in title:
                    return idx
        return None

    def recommend(self, query, top_k: int = 10, sort_by: str = "final", quality_boost: bool = True):
        """
        Computes cosine similarity on-the-fly using sparse dot product.
        Supports sort_by='final' (90% similarity + 8% rating + 2% popularity)
        or sort_by='similarity' (100% pure content similarity).
        Latency: < 20ms for 15,000+ items.
        """
        target_idx = self.find_movie_index(query)
        if target_idx is None:
            return []

        start_t = time.time()
        # Sparse matrix dot product: (1 x N) . (N x M) = (1 x M) using precomputed CSR transpose
        sim_csr = self.tfidf_matrix[target_idx].dot(self._tfidf_T).toarray().ravel()
        if self._dense_f32 is not None and self._dense_alpha > 0.0:
            sim_dense = self._dense_f32.dot(self._dense_f32[target_idx]).astype(np.float64)
            sim_vector = self._dense_alpha * sim_dense + (1.0 - self._dense_alpha) * sim_csr
        else:
            sim_vector = sim_csr

        # Zero out the query movie itself
        sim_vector[target_idx] = -1.0

        # M1 Tone/Genre Compatibility soft multiplier (only for final re-ranking, pure similarity untouched)
        tone_mult = np.ones(len(sim_vector), dtype=np.float64)
        if not self._is_anim[target_idx] and not self._is_fam[target_idx]:
            tone_mult[self._is_anim & self._is_fam] *= 0.65
            tone_mult[self._is_anim & (~self._is_fam)] *= 0.80
        if not self._is_com[target_idx] and self._is_serious[target_idx]:
            tone_mult[self._is_com & (~self._is_act_crime)] *= 0.72

        # Quality re-ranking: 90% tone-adjusted content similarity + 8% Bayesian rating + 2% log1p(vote_count)
        final_scores = (sim_vector * tone_mult) * ITEM_TO_ITEM_WEIGHTS[0] + self._quality

        if not quality_boost or sort_by == "similarity":
            ranking_scores = sim_vector
        else:
            ranking_scores = final_scores

        n_items = len(ranking_scores)
        if top_k <= 0 or n_items == 0:
            return []
        k = min(top_k, n_items)
        if k < n_items:
            part_indices = np.argpartition(ranking_scores, -k)[-k:]
            top_indices = part_indices[np.argsort(ranking_scores[part_indices])[::-1]]
        else:
            top_indices = np.argsort(ranking_scores)[::-1]
        elapsed_ms = round((time.time() - start_t) * 1000, 2)

        results = []
        for rank, idx in enumerate(top_indices, 1):
            row = self.movies_df.iloc[idx]
            raw_poster = row.get("poster_path", "")
            poster_path = "" if pd.isna(raw_poster) else str(raw_poster)
            raw_vote_count = row.get("vote_count", 0)
            vote_count = 0 if pd.isna(raw_vote_count) else int(raw_vote_count)
            raw_media_type = row.get("media_type", "movie")
            media_type = "movie" if pd.isna(raw_media_type) or str(raw_media_type).strip() == "" else str(raw_media_type).strip().lower()
            results.append({
                "rank": rank,
                "movieId": int(row["id"]),
                "media_type": media_type,
                "title": row["title"],
                "release_year": int(row.get("release_year", 0)),
                "genres": row.get("genres_clean", ""),
                "director": row.get("director_clean", ""),
                "language": row.get("original_language", ""),
                "vote_average": float(row.get("vote_average", 0.0)),
                "vote_count": vote_count,
                "popularity": float(row.get("popularity", 0.0)),
                "poster_path": poster_path,
                "similarity_score": round(float(sim_vector[idx]), 4),
                "final_score": round(float(final_scores[idx]), 4),
                "query_time_ms": elapsed_ms
            })

        return results

    def recommend_for_profile(
        self,
        liked_movie_ids,
        disliked_movie_ids=None,
        top_k: int = 10,
        weights=PERSONAL_HYBRID_WEIGHTS,
    ):
        """
        Hybrid personal recommendation ("For You", /api/recommend/personal):
        L2-normalized mean TF-IDF vector of liked movies (optionally subtracting 0.25x
        mean disliked vector), combined with TMDb Bayesian vote_average (m=50) and
        normalized log1p(vote_count) using PERSONAL_HYBRID_WEIGHTS (0.50 / 0.25 / 0.25).
        Falls back to top quality/popular catalog movies for cold-start users (0 valid likes).
        """
        start_t = time.time()
        liked_indices = [self.id_to_idx[int(m)] for m in (liked_movie_ids or []) if int(m) in self.id_to_idx]
        disliked_indices = [self.id_to_idx[int(m)] for m in (disliked_movie_ids or []) if int(m) in self.id_to_idx]
        exclude_set = set(liked_indices) | set(disliked_indices)

        n_items = len(self.movies_df)
        if top_k <= 0 or n_items == 0:
            return [], "empty_catalog"

        if not liked_indices:
            # Cold-start fallback: rank by Bayesian TMDb rating (m=50) + normalized log1p(vote_count)
            _, w_rat, w_pop = weights
            w_sum = w_rat + w_pop
            if w_sum > 0:
                ranking_scores = (
                    w_rat * self._personal_bayes_rating + w_pop * self._personal_log_votecount
                ) / w_sum
            else:
                ranking_scores = 0.5 * self._personal_bayes_rating + 0.5 * self._personal_log_votecount
            for ex in exclude_set:
                ranking_scores[ex] = -1.0
            k = min(top_k, n_items)
            part = np.argpartition(ranking_scores, -k)[-k:]
            top_indices = part[np.argsort(ranking_scores[part])[::-1]]
            elapsed_ms = round((time.time() - start_t) * 1000, 2)
            sim_vector = np.zeros(n_items, dtype=np.float64)
            final_scores = ranking_scores
            strategy = "cold_start_fallback"
        else:
            prof = np.asarray(self.tfidf_matrix[liked_indices].mean(axis=0)).ravel()
            if disliked_indices:
                neg_prof = np.asarray(self.tfidf_matrix[disliked_indices].mean(axis=0)).ravel()
                prof = prof - 0.25 * neg_prof
            norm = np.linalg.norm(prof)
            if norm > 0:
                prof = prof / norm

            sim_csr = np.asarray(self.tfidf_matrix.dot(prof)).ravel()
            if self._dense_f32 is not None and self._dense_alpha > 0.0:
                d_prof = self._dense_f32[liked_indices].mean(axis=0)
                if disliked_indices:
                    d_prof = d_prof - 0.25 * self._dense_f32[disliked_indices].mean(axis=0)
                d_norm = np.linalg.norm(d_prof)
                if d_norm > 0:
                    d_prof = d_prof / d_norm
                sim_dense = self._dense_f32.dot(d_prof).astype(np.float64)
                sim_vector = self._dense_alpha * sim_dense + (1.0 - self._dense_alpha) * sim_csr
            else:
                sim_vector = sim_csr
            w_sim, w_rat, w_pop = weights
            quality = w_rat * self._personal_bayes_rating + w_pop * self._personal_log_votecount
            final_scores = w_sim * sim_vector + quality
            for ex in exclude_set:
                final_scores[ex] = -1.0

            k = min(top_k, n_items)
            part = np.argpartition(final_scores, -k)[-k:]
            top_indices = part[np.argsort(final_scores[part])[::-1]]
            elapsed_ms = round((time.time() - start_t) * 1000, 2)
            strategy = "hybrid_user_profile"

        # Compute per-recommendation "because_you_liked" explanation (< 0.3 ms)
        because_map = {}
        if liked_indices and len(top_indices) > 0:
            top_arr = np.asarray(top_indices, dtype=np.int64)
            liked_arr = np.asarray(liked_indices, dtype=np.int64)
            pair_csr = self.tfidf_matrix[top_arr].dot(self.tfidf_matrix[liked_arr].T).toarray()
            if self._dense_f32 is not None and self._dense_alpha > 0.0:
                pair_dense = self._dense_f32[top_arr].dot(self._dense_f32[liked_arr].T).astype(np.float64)
                pair_sim = self._dense_alpha * pair_dense + (1.0 - self._dense_alpha) * pair_csr
            else:
                pair_sim = pair_csr
            best_pos = np.argmax(pair_sim, axis=1)
            for row_i, item_idx in enumerate(top_arr):
                best_liked_idx = int(liked_arr[int(best_pos[row_i])])
                l_row = self.movies_df.iloc[best_liked_idx]
                because_map[int(item_idx)] = {
                    "movieId": int(l_row["id"]),
                    "title": str(l_row["title"]),
                }

        results = []
        for rank, idx in enumerate(top_indices, 1):
            if idx in exclude_set:
                continue
            row = self.movies_df.iloc[idx]
            raw_poster = row.get("poster_path", "")
            poster_path = "" if pd.isna(raw_poster) else str(raw_poster)
            raw_vc = row.get("vote_count", 0)
            vote_count = 0 if pd.isna(raw_vc) else int(raw_vc)
            raw_mt = row.get("media_type", "movie")
            media_type = "movie" if pd.isna(raw_mt) or str(raw_mt).strip() == "" else str(raw_mt).strip().lower()
            item_obj = {
                "rank": rank,
                "movieId": int(row["id"]),
                "media_type": media_type,
                "title": row["title"],
                "release_year": int(row.get("release_year", 0)),
                "genres": row.get("genres_clean", ""),
                "director": row.get("director_clean", ""),
                "language": row.get("original_language", ""),
                "vote_average": float(row.get("vote_average", 0.0)),
                "vote_count": vote_count,
                "popularity": float(row.get("popularity", 0.0)),
                "poster_path": poster_path,
                "similarity_score": round(float(sim_vector[idx]), 4),
                "final_score": round(float(final_scores[idx]), 4),
                "query_time_ms": elapsed_ms,
            }
            if int(idx) in because_map:
                item_obj["because_you_liked"] = because_map[int(idx)]
            results.append(item_obj)
        return results, strategy

def _prefix_entity_tokens(series: pd.Series, prefix: str, repeat: int = 1) -> list:
    out = []
    for val in series.fillna("").astype(str):
        toks = []
        for part in val.split(","):
            slug = re.sub(r"[^a-z0-9]+", "_", part.strip().lower()).strip("_")
            if slug:
                toks.append(f"{prefix}_{slug}")
        if repeat > 1 and toks:
            toks = toks * repeat
        out.append(" ".join(toks))
    return out


def _era_tokens(years: pd.Series) -> list:
    out = []
    for y in pd.to_numeric(years, errors="coerce").fillna(0).astype(int):
        out.append(f"era_{(y // 10) * 10}s" if y >= 1900 else "")
    return out


def build_multifield_csr(df_gold: pd.DataFrame, field_weights=(0.45, 0.30, 0.35, 0.30, 0.10)):
    """Builds M1 Entity-Tokenized Multi-Field L2-normalized sparse CSR matrix."""
    w_ov, w_gen, w_kw, w_ppl, w_era = field_weights
    v_ov = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), max_features=14000, sublinear_tf=True, min_df=2)
    v_gen = TfidfVectorizer(token_pattern=r"[a-z0-9_]+", max_features=100, sublinear_tf=False)
    v_kw = TfidfVectorizer(token_pattern=r"[a-z0-9_]+", max_features=4500, sublinear_tf=True, min_df=2)
    v_ppl = TfidfVectorizer(token_pattern=r"[a-z0-9_]+", max_features=6000, sublinear_tf=True, min_df=2)
    v_era = TfidfVectorizer(token_pattern=r"[a-z0-9_]+", max_features=30, sublinear_tf=False)

    X_ov = normalize(v_ov.fit_transform(df_gold["overview"].fillna("").astype(str)), norm="l2") * w_ov
    X_gen = normalize(v_gen.fit_transform(_prefix_entity_tokens(df_gold["genres_clean"], "genre")), norm="l2") * w_gen
    X_kw = normalize(v_kw.fit_transform(_prefix_entity_tokens(df_gold["keywords_clean"], "kw")), norm="l2") * w_kw

    dir_t = _prefix_entity_tokens(df_gold["director_clean"], "dir", repeat=2)
    cast_t = _prefix_entity_tokens(df_gold["top_cast_clean"], "cast", repeat=1)
    wr_t = _prefix_entity_tokens(df_gold["writers_producers_clean"], "wr", repeat=1)
    ppl_corpus = [f"{a} {b} {c}".strip() for a, b, c in zip(dir_t, cast_t, wr_t)]
    X_ppl = normalize(v_ppl.fit_transform(ppl_corpus), norm="l2") * w_ppl
    X_era = normalize(v_era.fit_transform(_era_tokens(df_gold["release_year"])), norm="l2") * w_era

    tfidf_matrix = hstack([X_ov, X_gen, X_kw, X_ppl, X_era], format="csr")
    tfidf_matrix = normalize(tfidf_matrix, norm="l2", copy=False)
    vectorizers = {"overview": v_ov, "genres": v_gen, "keywords": v_kw, "people": v_ppl, "era": v_era}
    return vectorizers, tfidf_matrix


def train_recommender():
    print("Training Content-Based Recommendation Model (M1 Multi-Field CSR)...\n", flush=True)

    gold_path = os.path.join(GOLD_DIR, "gold_movies_features.parquet")
    if not os.path.exists(gold_path):
        raise FileNotFoundError(f"Missing Gold features table: {gold_path}. Run build_gold.py first.")

    print(f"[Recommender 1/3] Loading Gold Feature Store: {gold_path}...", flush=True)
    df_gold = pd.read_parquet(gold_path)
    total_movies = len(df_gold)
    print(f"Total Movies in Catalog: {total_movies}", flush=True)

    print("[Recommender 2/3] Fitting M1 Entity-Tokenized Multi-Field CSR Matrix...", flush=True)
    t0 = time.time()
    vectorizer, tfidf_matrix = build_multifield_csr(df_gold)
    fit_time = round(time.time() - t0, 2)
    total_vocab = tfidf_matrix.shape[1]
    csr_mib = round((tfidf_matrix.data.nbytes + tfidf_matrix.indices.nbytes + tfidf_matrix.indptr.nbytes) / (1024 * 1024), 2)
    print(f"TF-IDF Matrix Shape: {tfidf_matrix.shape} (Total Features: {total_vocab} terms)")
    print(f"Matrix Memory: {csr_mib} MiB (Sparse CSR) | Fit time: {fit_time}s")

    print("[Recommender 3/3] Saving Model Artifacts to models/...", flush=True)
    tfidf_artifact_path = os.path.join(MODELS_DIR, "recommender_tfidf.joblib")
    index_artifact_path = os.path.join(MODELS_DIR, "recommender_index.joblib")

    joblib.dump({"vectorizer": vectorizer, "tfidf_matrix": tfidf_matrix, "model_arch": "multifield_csr_m1"}, tfidf_artifact_path, compress=3)
    
    # Store minimal metadata for inference to save disk & RAM
    inference_cols = [
        "id", "media_type", "title", "release_year", "genres_clean",
        "director_clean", "top_cast_clean", "original_language",
        "vote_average", "vote_count", "popularity", "poster_path"
    ]
    if "media_type" not in df_gold.columns:
        df_gold["media_type"] = "movie"
    df_inference = df_gold[inference_cols].copy()
    joblib.dump(df_inference, index_artifact_path, compress=3)

    size_tfidf_kb = round(os.path.getsize(tfidf_artifact_path) / 1024, 2)
    size_idx_kb = round(os.path.getsize(index_artifact_path) / 1024, 2)

    print(f"Saved: {tfidf_artifact_path} ({size_tfidf_kb} KB)")
    print(f"Saved: {index_artifact_path} ({size_idx_kb} KB)")

    # Run Demonstration Tests (attach M2 dense embeddings if aligned)
    dense_path = os.path.join(MODELS_DIR, "recommender_dense_fp16.npy")
    dense_emb = None
    if os.path.exists(dense_path):
        cand_dense = np.load(dense_path)
        if cand_dense.shape[0] == len(df_inference):
            dense_emb = cand_dense
            print(f"Loaded aligned M2 dense embeddings: {dense_path} {dense_emb.shape} (alpha={DENSE_HYBRID_ALPHA})")
    recommender = MovieRecommender(vectorizer, tfidf_matrix, df_inference, dense_embeddings=dense_emb)
    test_queries = ["The Dark Knight", "Princess Mononoke", "Parasite"]

    print("\n" + "="*70)
    print("DEMONSTRATION: REAL-TIME MOVIE RECOMMENDATIONS")
    print("="*70)

    for q in test_queries:
        recs = recommender.recommend(q, top_k=5)
        if recs:
            print(f"\nRecommendations for: '{q}' (Query Time: {recs[0]['query_time_ms']} ms):")
            for r in recs:
                print(f"  #{r['rank']} {r['title']} ({r['release_year']}) [{r['language'].upper()}] - Similarity: {r['similarity_score']} | Director: {r['director']} | Genres: {r['genres']}")
        else:
            print(f"\nMovie not found for query: '{q}'")

    print("\nRecommendation Model Training Completed.")
    return recommender

if __name__ == "__main__":
    train_recommender()
