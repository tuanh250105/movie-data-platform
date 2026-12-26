"""
Content-Based Movie Recommendation Engine Training Script.
Trains TF-IDF Vectorizer on Gold Layer Metadata Soup and implements
real-time sparse cosine similarity retrieval with quality re-ranking.
Outputs: models/recommender_tfidf.joblib & models/recommender_index.joblib
"""

import os
import time
import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer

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


class MovieRecommender:
    def __init__(self, vectorizer=None, tfidf_matrix=None, movies_df=None):
        self.vectorizer = vectorizer
        self.tfidf_matrix = tfidf_matrix
        self._tfidf_T = tfidf_matrix.T.tocsr() if tfidf_matrix is not None else None
        self._quality = None
        self._personal_bayes_rating = None
        self._personal_log_votecount = None
        if movies_df is not None:
            self.movies_df = movies_df.reset_index(drop=True)
            self._build_indices()
            vote_avg = self.movies_df["vote_average"].fillna(0.0).to_numpy(dtype=np.float64)
            vote_cnt = self.movies_df["vote_count"].fillna(0.0).to_numpy(dtype=np.float64)
            pop = self.movies_df["popularity"].fillna(0.0).to_numpy(dtype=np.float64)

            # Item-to-item quality vector (0.90 / 0.08 / 0.02)
            norm_rating = np.clip(vote_avg / 10.0, 0.0, 1.0)
            norm_pop = np.clip(pop / 100.0, 0.0, 1.0)
            self._quality = ITEM_TO_ITEM_WEIGHTS[1] * norm_rating + ITEM_TO_ITEM_WEIGHTS[2] * norm_pop

            # Personal hybrid quality components: Bayesian TMDb rating (m=50) + normalized log1p(vote_count)
            valid_r = vote_cnt > 0
            global_mean = float(np.average(vote_avg[valid_r], weights=vote_cnt[valid_r])) if valid_r.any() else 6.5
            bayes_rat = (vote_cnt * vote_avg + PERSONAL_BAYES_PRIOR_M * global_mean) / (vote_cnt + PERSONAL_BAYES_PRIOR_M)
            self._personal_bayes_rating = np.clip(bayes_rat / 10.0, 0.0, 1.0)
            log_vc = np.log1p(vote_cnt)
            max_log_vc = float(log_vc.max()) if len(log_vc) > 0 else 1.0
            self._personal_log_votecount = log_vc / max(1e-9, max_log_vc)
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
        sim_vector = self.tfidf_matrix[target_idx].dot(self._tfidf_T).toarray().ravel()

        # Zero out the query movie itself
        sim_vector[target_idx] = -1.0

        # Quality re-ranking: 90% content similarity + 8% normalized rating + 2% popularity
        final_scores = sim_vector * 0.90 + self._quality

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
            results.append({
                "rank": rank,
                "movieId": int(row["id"]),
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

            sim_vector = np.asarray(self.tfidf_matrix.dot(prof)).ravel()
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

        results = []
        for rank, idx in enumerate(top_indices, 1):
            if idx in exclude_set:
                continue
            row = self.movies_df.iloc[idx]
            raw_poster = row.get("poster_path", "")
            poster_path = "" if pd.isna(raw_poster) else str(raw_poster)
            raw_vc = row.get("vote_count", 0)
            vote_count = 0 if pd.isna(raw_vc) else int(raw_vc)
            results.append({
                "rank": rank,
                "movieId": int(row["id"]),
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
            })
        return results, strategy

def train_recommender():
    print("Training Content-Based Recommendation Model...\n", flush=True)

    gold_path = os.path.join(GOLD_DIR, "gold_movies_features.parquet")
    if not os.path.exists(gold_path):
        raise FileNotFoundError(f"Missing Gold features table: {gold_path}. Run build_gold.py first.")

    print(f"[Recommender 1/3] Loading Gold Feature Store: {gold_path}...", flush=True)
    df_gold = pd.read_parquet(gold_path)
    total_movies = len(df_gold)
    print(f"Total Movies in Catalog: {total_movies}", flush=True)

    print("[Recommender 2/3] Fitting TF-IDF Vectorizer on Metadata Soup...", flush=True)
    vectorizer = TfidfVectorizer(
        max_features=20000,
        ngram_range=(1, 2),
        min_df=2,
        sublinear_tf=True,
        stop_words="english"
    )

    t0 = time.time()
    tfidf_matrix = vectorizer.fit_transform(df_gold["metadata_soup"].fillna(""))
    fit_time = round(time.time() - t0, 2)
    print(f"TF-IDF Matrix Shape: {tfidf_matrix.shape} (Vocabulary: {len(vectorizer.vocabulary_)} terms)")
    print(f"Matrix Memory: {round(tfidf_matrix.data.nbytes / (1024 * 1024), 2)} MB (Sparse CSR) | Fit time: {fit_time}s")

    print("[Recommender 3/3] Saving Model Artifacts to models/...", flush=True)
    # Save model artifacts
    tfidf_artifact_path = os.path.join(MODELS_DIR, "recommender_tfidf.joblib")
    index_artifact_path = os.path.join(MODELS_DIR, "recommender_index.joblib")

    joblib.dump({"vectorizer": vectorizer, "tfidf_matrix": tfidf_matrix}, tfidf_artifact_path, compress=3)
    
    # Store minimal metadata for inference to save disk & RAM
    inference_cols = [
        "id", "title", "release_year", "genres_clean",
        "director_clean", "top_cast_clean", "original_language",
        "vote_average", "vote_count", "popularity", "poster_path"
    ]
    df_inference = df_gold[inference_cols].copy()
    joblib.dump(df_inference, index_artifact_path, compress=3)

    size_tfidf_kb = round(os.path.getsize(tfidf_artifact_path) / 1024, 2)
    size_idx_kb = round(os.path.getsize(index_artifact_path) / 1024, 2)

    print(f"Saved: {tfidf_artifact_path} ({size_tfidf_kb} KB)")
    print(f"Saved: {index_artifact_path} ({size_idx_kb} KB)")

    # Run Demonstration Tests
    recommender = MovieRecommender(vectorizer, tfidf_matrix, df_inference)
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
