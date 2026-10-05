"""
Movie Lakehouse Serving Tier - REST API Backend.
Provides high-performance endpoints for:
1. Health check & system diagnostics: GET /api/health
2. Movie search with Fast-Path TMDb fallback: GET /api/search?q=...
3. Primary key content-based recommendations: GET /api/recommend/<int:movie_id>
4. Real-time review sentiment scoring with confidence guards: POST /api/sentiment
"""

import os
import sys
import time
import joblib
import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional
from flask import Flask, request, jsonify
from flask_cors import CORS

# Resolve paths
SERVING_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(SERVING_DIR, "..", ".."))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src", "models"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src", "ingestion"))

from train_recommendation import MovieRecommender
from on_demand_ingest import fetch_and_cache_movie_on_demand

# Initialize Flask application
app = Flask(__name__)
CORS(app)  # Enable Cross-Origin Resource Sharing for decoupled frontend UIs

# Global State & Metrics
SERVER_START_TIME = time.time()
MODELS_DIR = os.path.join(PROJECT_ROOT, "models")
GOLD_DIR = os.path.join(PROJECT_ROOT, "data", "gold")

# Rate limiter for On-Demand Fast-Path ingestion (Max 10 calls per minute)
FAST_PATH_RATE_LIMIT_PER_MINUTE = 10
fast_path_call_history: List[float] = []

print("Initializing Movie Serving Platform...", flush=True)

# 1. Load Recommender Artifacts
tfidf_path = os.path.join(MODELS_DIR, "recommender_tfidf.joblib")
index_path = os.path.join(MODELS_DIR, "recommender_index.joblib")

if not os.path.exists(tfidf_path) or not os.path.exists(index_path):
    raise FileNotFoundError(
        f"Missing recommender artifacts. Ensure train_recommendation.py has been run."
    )

print(f"Loading Recommender Models from {MODELS_DIR}...", flush=True)
tfidf_artifact = joblib.load(tfidf_path)
df_inference = joblib.load(index_path)

recommender = MovieRecommender(
    vectorizer=tfidf_artifact["vectorizer"],
    tfidf_matrix=tfidf_artifact["tfidf_matrix"],
    movies_df=df_inference
)
print(f"Recommender Ready: Catalog size = {len(df_inference)} movies.", flush=True)

# 2. Load Sentiment Classifier
sentiment_path = os.path.join(MODELS_DIR, "sentiment_pipeline.joblib")
if not os.path.exists(sentiment_path):
    raise FileNotFoundError(f"Missing sentiment model: {sentiment_path}")

print("Loading Sentiment Pipeline from {sentiment_path}...", flush=True)
sentiment_pipeline = joblib.load(sentiment_path)
print("Sentiment Classifier Ready.", flush=True)

# 3. Warmup Inference Engines (Eliminate First-Request Cold-Start Latency)
print("Warming up inference engines...", flush=True)
_ = sentiment_pipeline.predict_proba(["warmup review sentence"])
_ = recommender.recommend(int(df_inference.iloc[0]["id"]), top_k=1)
print("Inference Engines Warmed Up.", flush=True)


def check_fast_path_rate_limit() -> bool:
    """Verifies whether a Fast-Path TMDb fetch is permitted under rate limits."""
    global fast_path_call_history
    current_t = time.time()
    # Retain calls within the last 60 seconds
    fast_path_call_history = [t for t in fast_path_call_history if current_t - t < 60.0]
    if len(fast_path_call_history) >= FAST_PATH_RATE_LIMIT_PER_MINUTE:
        return False
    fast_path_call_history.append(current_t)
    return True


# -------------------------------------------------------------
# 1. HEALTH CHECK ENDPOINT
# -------------------------------------------------------------
@app.route("/api/health", methods=["GET"])
def health_check():
    """Returns real-time service health, model load status, and uptime."""
    uptime_sec = round(time.time() - SERVER_START_TIME, 2)
    return jsonify({
        "status": "HEALTHY",
        "service": "Movie Lakehouse Serving API",
        "uptime_seconds": uptime_sec,
        "models": {
            "recommender": {
                "status": "LOADED",
                "catalog_size": len(recommender.movies_df),
                "features_dimension": recommender.tfidf_matrix.shape[1],
                "default_sort_strategy": "final (0.90 Sim + 0.08 Rating + 0.02 Pop)"
            },
            "sentiment_classifier": {
                "status": "LOADED",
                "algorithm": "TF-IDF (10000) + Balanced Logistic Regression"
            }
        },
        "fast_path_ingest": {
            "status": "ENABLED",
            "timeout_seconds": 5.0,
            "rate_limit_per_minute": FAST_PATH_RATE_LIMIT_PER_MINUTE,
            "calls_in_last_minute": len(fast_path_call_history)
        }
    }), 200


# -------------------------------------------------------------
# 2. MOVIE SEARCH & DISAMBIGUATION ENDPOINT
# -------------------------------------------------------------
@app.route("/api/search", methods=["GET"])
def search_movies():
    """
    Search autocomplete and disambiguation layer.
    Searches local catalog by query string, sorting matches by vote_count descending.
    If 0 matches found (Cache Miss), triggers Fast-Path On-Demand TMDb ingestion.
    """
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify({
            "status": "error",
            "message": "Query parameter 'q' is required."
        }), 400

    try:
        limit = int(request.args.get("limit", 10))
        limit = max(1, min(limit, 50))
    except ValueError:
        limit = 10

    start_t = time.time()
    q_lower = query.lower()
    df = recommender.movies_df

    # Case-insensitive substring search in local Gold catalog
    matches = df[df["title"].str.lower().str.contains(q_lower, na=False)].copy()

    if not matches.empty:
        # Sort candidates by vote_count descending to prioritize prominent works
        sorted_matches = matches.sort_values(by="vote_count", ascending=False).head(limit)
        results = []
        for _, row in sorted_matches.iterrows():
            results.append({
                "id": int(row["id"]),
                "title": row["title"],
                "release_year": int(row.get("release_year", 0)),
                "director": row.get("director_clean", ""),
                "genres": row.get("genres_clean", ""),
                "original_language": row.get("original_language", ""),
                "vote_average": float(row.get("vote_average", 0.0)),
                "vote_count": int(row.get("vote_count", 0)),
                "popularity": float(row.get("popularity", 0.0)),
                "poster_path": row.get("poster_path", "")
            })

        elapsed_ms = round((time.time() - start_t) * 1000, 2)
        return jsonify({
            "status": "success",
            "query": query,
            "source": "local_catalog",
            "count": len(results),
            "latency_ms": elapsed_ms,
            "results": results
        }), 200

    # Cache Miss: Trigger Fast-Path on-demand ingestion
    if not check_fast_path_rate_limit():
        elapsed_ms = round((time.time() - start_t) * 1000, 2)
        return jsonify({
            "status": "success",
            "query": query,
            "source": "cache_miss",
            "count": 0,
            "latency_ms": elapsed_ms,
            "results": [],
            "notice": "Fast-Path rate limit reached (10 calls/min). Please try again shortly."
        }), 200

    try:
        fetched_movie = fetch_and_cache_movie_on_demand(query)
        elapsed_ms = round((time.time() - start_t) * 1000, 2)
        if fetched_movie:
            candidate = {
                "id": int(fetched_movie["id"]),
                "title": fetched_movie["title"],
                "release_year": int((fetched_movie.get("release_date") or "0")[:4] or 0),
                "director": "",
                "genres": fetched_movie.get("genres", ""),
                "original_language": fetched_movie.get("original_language", ""),
                "vote_average": float(fetched_movie.get("vote_average", 0.0)),
                "vote_count": int(fetched_movie.get("vote_count", 0)),
                "popularity": float(fetched_movie.get("popularity", 0.0)),
                "poster_path": fetched_movie.get("poster_path", "")
            }
            return jsonify({
                "status": "success",
                "query": query,
                "source": "on_demand_fast_path",
                "count": 1,
                "latency_ms": elapsed_ms,
                "notice": "Movie fetched dynamically from TMDb and queued into Bronze storage.",
                "results": [candidate]
            }), 200
    except Exception as e:
        elapsed_ms = round((time.time() - start_t) * 1000, 2)
        return jsonify({
            "status": "success",
            "query": query,
            "source": "cache_miss",
            "count": 0,
            "latency_ms": elapsed_ms,
            "results": [],
            "notice": f"Fast-Path fetch failed or timed out: {str(e)}"
        }), 200

    elapsed_ms = round((time.time() - start_t) * 1000, 2)
    return jsonify({
        "status": "success",
        "query": query,
        "source": "cache_miss",
        "count": 0,
        "latency_ms": elapsed_ms,
        "results": []
    }), 200


# -------------------------------------------------------------
# 3. MOVIE RECOMMENDATION ENDPOINT
# -------------------------------------------------------------
@app.route("/api/recommend/<int:movie_id>", methods=["GET"])
def get_recommendations(movie_id: int):
    """
    Computes top-k recommendations for a given movie_id using sparse TF-IDF Cosine Similarity.
    Supports sort_by='final' (re-ranking: 0.90 Sim + 0.08 Rating + 0.02 Pop) or 'similarity' (100% content).
    Returns HTTP 404 if movie_id is not present in the catalog.
    """
    try:
        top_k = int(request.args.get("top_k", 10))
        top_k = max(1, min(top_k, 30))
    except ValueError:
        top_k = 10

    sort_by = request.args.get("sort_by", "final").strip().lower()
    if sort_by not in ["final", "similarity"]:
        sort_by = "final"

    # Verify movie_id existence in Gold index
    target_idx = recommender.find_movie_index(movie_id)
    if target_idx is None:
        return jsonify({
            "status": "error",
            "error_code": "MOVIE_NOT_FOUND",
            "movie_id": movie_id,
            "message": f"Movie with ID {movie_id} was not found in the Gold feature catalog.",
            "hint": "Use /api/search?q=... to find valid movie IDs."
        }), 404

    target_movie = recommender.movies_df.iloc[target_idx]
    recs = recommender.recommend(movie_id, top_k=top_k, sort_by=sort_by)

    query_latency_ms = recs[0]["query_time_ms"] if recs else 0.0

    return jsonify({
        "status": "success",
        "target_movie": {
            "id": int(target_movie["id"]),
            "title": target_movie["title"],
            "release_year": int(target_movie.get("release_year", 0)),
            "director": target_movie.get("director_clean", ""),
            "genres": target_movie.get("genres_clean", ""),
            "original_language": target_movie.get("original_language", ""),
            "vote_average": float(target_movie.get("vote_average", 0.0)),
            "vote_count": int(target_movie.get("vote_count", 0)),
            "popularity": float(target_movie.get("popularity", 0.0)),
            "poster_path": target_movie.get("poster_path", "")
        },
        "strategy": {
            "sort_by": sort_by,
            "weights": "0.90 Sim + 0.08 Rating + 0.02 Pop" if sort_by == "final" else "100% Pure Cosine Similarity"
        },
        "query_latency_ms": query_latency_ms,
        "recommendations_count": len(recs),
        "recommendations": recs
    }), 200


# -------------------------------------------------------------
# 4. SENTIMENT ANALYSIS ENDPOINT
# -------------------------------------------------------------
@app.route("/api/sentiment", methods=["POST"])
def analyze_sentiment():
    """
    Analyzes movie review sentiment using TF-IDF + Balanced Logistic Regression.
    Computes probabilities and includes a confidence guard flag for ambiguous inputs.
    """
    data = request.get_json(silent=True)
    if not data or not isinstance(data, dict):
        return jsonify({
            "status": "error",
            "message": "Invalid JSON payload. Body must be a JSON object."
        }), 400

    review_text = (data.get("review_text") or data.get("text") or "").strip()
    if not review_text:
        return jsonify({
            "status": "error",
            "message": "Missing 'review_text' or 'text' field in JSON request body."
        }), 400

    start_t = time.time()

    # Predict probabilities: [P(Negative), P(Positive)]
    probs = sentiment_pipeline.predict_proba([review_text])[0]
    p_neg = float(probs[0])
    p_pos = float(probs[1])

    pred = int(sentiment_pipeline.predict([review_text])[0])
    pred_label = "positive" if pred == 1 else "negative"

    # Confidence calculation: Margin between positive and negative probabilities
    margin = abs(p_pos - p_neg)
    if margin < 0.20:
        confidence = "low"
        warning = "Model confidence is low due to mixed, subtle, or ambiguous sentiment cues."
    elif margin < 0.50:
        confidence = "medium"
        warning = None
    else:
        confidence = "high"
        warning = None

    elapsed_ms = round((time.time() - start_t) * 1000, 2)

    response = {
        "status": "success",
        "predicted_sentiment": pred_label,
        "label_id": pred,
        "confidence": confidence,
        "probabilities": {
            "positive": round(p_pos, 4),
            "negative": round(p_neg, 4)
        },
        "latency_ms": elapsed_ms
    }
    if warning:
        response["warning"] = warning

    return jsonify(response), 200


if __name__ == "__main__":
    host = os.getenv("API_HOST", "127.0.0.1")
    port = int(os.getenv("API_PORT", 5000))
    print(f"Starting Serving API on http://{host}:{port}...", flush=True)
    app.run(host=host, port=port, debug=False)
