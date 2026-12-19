"""
Movie Lakehouse Serving Tier - REST API Backend & Static Web UI.
Provides high-performance endpoints for:
1. Web UI: GET /
2. Health check & system diagnostics: GET /api/health
3. Movie search with Fast-Path TMDb fallback: GET /api/search?q=...
4. Primary key content-based recommendations: GET /api/recommend/<int:movie_id>
5. Real-time review sentiment scoring with confidence & short-text guards: POST /api/sentiment
"""

import os
import sys
import json
import time
import threading
import joblib
import numpy as np
import pandas as pd
from typing import List, Set
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

# Resolve paths
SERVING_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(SERVING_DIR, "..", ".."))
STATIC_DIR = os.path.join(SERVING_DIR, "static")
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src", "models"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src", "ingestion"))

from train_recommendation import MovieRecommender
from on_demand_ingest import (
    fetch_and_cache_movie_on_demand,
    is_bronze_mounted,
    FAST_PATH_TIMEOUT_SECONDS,
    FAST_PATH_RETRIES,
)
from tmdb_client import has_tmdb_api_key, sanitize_log_message

# Initialize Flask application
app = Flask(__name__, static_folder=STATIC_DIR, static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # 64 KB max request body

# Configure CORS from environment (default: same-origin since UI is served from /)
cors_origins_env = os.getenv("CORS_ORIGINS", "").strip()
if cors_origins_env:
    origins = [o.strip() for o in cors_origins_env.split(",") if o.strip()]
    CORS(app, resources={r"/api/*": {"origins": origins if origins != ["*"] else "*"}})

# Global State & Constants
SERVER_START_TIME = time.time()
MODELS_DIR = os.getenv("MODELS_DIR", os.path.join(PROJECT_ROOT, "models"))
MAX_SEARCH_QUERY_LEN = 100
MAX_SENTIMENT_TEXT_LEN = 5000
MIN_SENTIMENT_WORD_COUNT = 10

# Thread-safe rate limiter for On-Demand Fast-Path ingestion (Max 10 calls per minute)
FAST_PATH_RATE_LIMIT_PER_MINUTE = 10
_rate_limit_lock = threading.Lock()
fast_path_call_history: List[float] = []

# Thread-safe tracking of movie IDs fetched via Fast-Path (not yet in TF-IDF matrix)
_fast_path_ids_lock = threading.Lock()
fast_path_movie_ids: Set[int] = set()

print("Initializing Movie Serving Platform...", flush=True)

# 1. Load Recommender Artifacts
tfidf_path = os.path.join(MODELS_DIR, "recommender_tfidf.joblib")
index_path = os.path.join(MODELS_DIR, "recommender_index.joblib")

if not os.path.exists(tfidf_path) or not os.path.exists(index_path):
    raise FileNotFoundError(
        "Missing recommender artifacts. Ensure train_recommendation.py has been run."
    )

print(f"Loading Recommender Models from {MODELS_DIR}...", flush=True)
tfidf_artifact = joblib.load(tfidf_path)
df_inference = joblib.load(index_path)

recommender = MovieRecommender(
    vectorizer=tfidf_artifact["vectorizer"],
    tfidf_matrix=tfidf_artifact["tfidf_matrix"],
    movies_df=df_inference,
)
# Precompute lowercase titles once at startup for fast regex-free search
_titles_lower = recommender.movies_df["title"].fillna("").astype(str).str.lower()
print(f"Recommender Ready: Catalog size = {len(recommender.movies_df)} movies.", flush=True)

# 2. Load Sentiment Classifier & Metadata
sentiment_path = os.path.join(MODELS_DIR, "sentiment_pipeline.joblib")
sentiment_metrics_path = os.path.join(MODELS_DIR, "sentiment_metrics.json")
if not os.path.exists(sentiment_path):
    raise FileNotFoundError(f"Missing sentiment model: {sentiment_path}")

print(f"Loading Sentiment Pipeline from {sentiment_path}...", flush=True)
sentiment_pipeline = joblib.load(sentiment_path)
sentiment_metadata = {}
if os.path.exists(sentiment_metrics_path):
    try:
        with open(sentiment_metrics_path, "r", encoding="utf-8") as f:
            sentiment_metadata = json.load(f)
    except Exception:
        app.logger.warning("Could not load sentiment_metrics.json metadata.")
print("Sentiment Classifier Ready.", flush=True)

# 3. Warmup Inference Engines (Eliminate First-Request Cold-Start Latency)
print("Warming up inference engines...", flush=True)
_ = sentiment_pipeline.predict_proba(["warmup review sentence"])
if len(recommender.movies_df) > 0:
    _ = recommender.recommend(int(recommender.movies_df.iloc[0]["id"]), top_k=1)
print("Inference Engines Warmed Up.", flush=True)


# -------------------------------------------------------------
# SHARED HELPERS
# -------------------------------------------------------------
def _safe_int(val, default: int = 0) -> int:
    if val is None or pd.isna(val):
        return default
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return default


def _safe_float(val, default: float = 0.0) -> float:
    if val is None or pd.isna(val):
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def _safe_str(val, default: str = "") -> str:
    if val is None or pd.isna(val):
        return default
    return str(val)


def _safe_release_year(row) -> int:
    if "release_year" in row and not pd.isna(row.get("release_year")):
        return _safe_int(row.get("release_year"), 0)
    raw_date = _safe_str(row.get("release_date", "")).strip()
    if len(raw_date) >= 4 and raw_date[:4].isdigit():
        return int(raw_date[:4])
    return 0


def _flatten_genres(val) -> str:
    """Converts either flat genre strings or Bronze JSON genre lists into a clean comma-separated string."""
    s = _safe_str(val).strip()
    if not s:
        return ""
    if s.startswith("["):
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list):
                names = [
                    str(item.get("name", "")).strip()
                    for item in parsed
                    if isinstance(item, dict) and item.get("name")
                ]
                return ", ".join(dict.fromkeys(names))
        except Exception:
            return ""
    return s


def serialize_movie(row, recommendable: bool = True) -> dict:
    """
    Unified JSON serializer for movie records across /api/search,
    /api/recommend/<id> target_movie, and Fast-Path candidates.
    Uses canonical keys (movieId, language) matching MovieRecommender.recommend().
    """
    genres_raw = row.get("genres_clean") if "genres_clean" in row else row.get("genres", "")
    lang_raw = row.get("original_language") if "original_language" in row else row.get("language", "")
    return {
        "movieId": _safe_int(row.get("id") if "id" in row else row.get("movieId"), 0),
        "title": _safe_str(row.get("title", "")),
        "release_year": _safe_release_year(row),
        "director": _safe_str(row.get("director_clean", row.get("director", ""))),
        "genres": _flatten_genres(genres_raw),
        "language": _safe_str(lang_raw),
        "vote_average": _safe_float(row.get("vote_average", 0.0)),
        "vote_count": _safe_int(row.get("vote_count", 0)),
        "popularity": _safe_float(row.get("popularity", 0.0)),
        "poster_path": _safe_str(row.get("poster_path", "")),
        "recommendable": bool(recommendable),
    }


def _get_fast_path_status() -> dict:
    """Evaluates whether Fast-Path TMDb ingestion is enabled and why if disabled."""
    if not has_tmdb_api_key():
        return {"enabled": False, "status": "DISABLED", "reason": "TMDB_API_KEY is not configured."}
    if not is_bronze_mounted():
        return {
            "enabled": False,
            "status": "DISABLED",
            "reason": "Bronze storage (data/raw/movies_metadata.csv) is not mounted.",
        }
    return {"enabled": True, "status": "ENABLED", "reason": None}


def _prune_and_count_fast_path_calls() -> int:
    """Thread-safely prunes timestamps older than 60s and returns recent call count."""
    with _rate_limit_lock:
        current_t = time.time()
        fast_path_call_history[:] = [t for t in fast_path_call_history if current_t - t < 60.0]
        return len(fast_path_call_history)


def check_fast_path_rate_limit() -> bool:
    """Thread-safely verifies and records a Fast-Path TMDb call under rate limits."""
    with _rate_limit_lock:
        current_t = time.time()
        fast_path_call_history[:] = [t for t in fast_path_call_history if current_t - t < 60.0]
        if len(fast_path_call_history) >= FAST_PATH_RATE_LIMIT_PER_MINUTE:
            return False
        fast_path_call_history.append(current_t)
        return True


# -------------------------------------------------------------
# GLOBAL JSON ERROR HANDLERS
# -------------------------------------------------------------
@app.errorhandler(400)
def handle_400(err):
    return jsonify({"status": "error", "error_code": "BAD_REQUEST", "message": "Bad request."}), 400


@app.errorhandler(404)
def handle_404(err):
    return jsonify({"status": "error", "error_code": "NOT_FOUND", "message": "Resource not found."}), 404


@app.errorhandler(405)
def handle_405(err):
    return jsonify({"status": "error", "error_code": "METHOD_NOT_ALLOWED", "message": "HTTP method not allowed."}), 405


@app.errorhandler(413)
def handle_413(err):
    return jsonify({
        "status": "error",
        "error_code": "PAYLOAD_TOO_LARGE",
        "message": "Request payload exceeds the 64 KB limit.",
    }), 413


@app.errorhandler(Exception)
def handle_exception(err):
    if isinstance(err, HTTPException):
        return jsonify({
            "status": "error",
            "error_code": err.name.upper().replace(" ", "_"),
            "message": err.description,
        }), err.code
    app.logger.exception("Unhandled server exception: %s", sanitize_log_message(str(err)))
    return jsonify({
        "status": "error",
        "error_code": "INTERNAL_SERVER_ERROR",
        "message": "An unexpected internal error occurred.",
    }), 500


# -------------------------------------------------------------
# 0. STATIC WEB UI
# -------------------------------------------------------------
@app.route("/", methods=["GET"])
def serve_index():
    """Serves the lightweight single-page Web UI."""
    return send_from_directory(STATIC_DIR, "index.html")


# -------------------------------------------------------------
# 1. HEALTH CHECK ENDPOINT
# -------------------------------------------------------------
@app.route("/api/health", methods=["GET"])
def health_check():
    """Returns real-time service health, model metadata, and Fast-Path status."""
    uptime_sec = round(time.time() - SERVER_START_TIME, 2)
    fp_state = _get_fast_path_status()
    recent_calls = _prune_and_count_fast_path_calls()

    clean_m = sentiment_metadata.get("clean_test") or sentiment_metadata
    sentiment_info = {
        "status": "LOADED",
        "variant": sentiment_metadata.get("variant_name", "unknown"),
        "algorithm": sentiment_metadata.get(
            "model_type", "TF-IDF + Balanced Logistic Regression"
        ),
        "evaluation_scope": sentiment_metadata.get("evaluation_scope", "clean_test"),
        "clean_test_metrics": {
            "accuracy": clean_m.get("accuracy"),
            "balanced_accuracy": clean_m.get("balanced_accuracy"),
            "macro_f1": clean_m.get("macro_f1"),
            "roc_auc": clean_m.get("roc_auc"),
        },
    }

    fp_payload = {
        "status": fp_state["status"],
        "timeout_seconds": FAST_PATH_TIMEOUT_SECONDS,
        "retries": FAST_PATH_RETRIES,
        "rate_limit_per_minute": FAST_PATH_RATE_LIMIT_PER_MINUTE,
        "calls_in_last_minute": recent_calls,
    }
    if fp_state["reason"]:
        fp_payload["disabled_reason"] = fp_state["reason"]

    return jsonify({
        "status": "HEALTHY",
        "service": "Movie Lakehouse Serving API",
        "uptime_seconds": uptime_sec,
        "models": {
            "recommender": {
                "status": "LOADED",
                "catalog_size": len(recommender.movies_df),
                "features_dimension": recommender.tfidf_matrix.shape[1],
                "default_sort_strategy": "final (0.90 Sim + 0.08 Rating + 0.02 Pop)",
            },
            "sentiment_classifier": sentiment_info,
        },
        "fast_path_ingest": fp_payload,
    }), 200


# -------------------------------------------------------------
# 2. MOVIE SEARCH & DISAMBIGUATION ENDPOINT
# -------------------------------------------------------------
@app.route("/api/search", methods=["GET"])
def search_movies():
    """
    Search autocomplete and disambiguation layer.
    Searches local catalog by query string (regex=False), sorting matches by vote_count descending.
    If 0 matches found (Cache Miss), triggers Fast-Path On-Demand TMDb ingestion if enabled.
    """
    query = request.args.get("q", "").strip()
    if not query:
        return jsonify({
            "status": "error",
            "error_code": "MISSING_QUERY",
            "message": "Query parameter 'q' is required.",
        }), 400

    if len(query) > MAX_SEARCH_QUERY_LEN:
        return jsonify({
            "status": "error",
            "error_code": "QUERY_TOO_LONG",
            "message": f"Query parameter 'q' must not exceed {MAX_SEARCH_QUERY_LEN} characters.",
        }), 400

    try:
        limit = int(request.args.get("limit", 10))
        limit = max(1, min(limit, 50))
    except ValueError:
        limit = 10

    start_t = time.perf_counter()
    q_lower = query.lower()
    df = recommender.movies_df

    # Case-insensitive literal substring search (regex=False prevents ReDoS & re.error)
    matches = df[_titles_lower.str.contains(q_lower, na=False, regex=False)]

    if not matches.empty:
        sorted_matches = matches.sort_values(by="vote_count", ascending=False).head(limit)
        results = [serialize_movie(row, recommendable=True) for _, row in sorted_matches.iterrows()]

        elapsed_ms = round((time.perf_counter() - start_t) * 1000, 2)
        return jsonify({
            "status": "success",
            "query": query,
            "source": "local_catalog",
            "count": len(results),
            "latency_ms": elapsed_ms,
            "results": results,
        }), 200

    # Cache Miss: Check Fast-Path availability before consuming rate-limit quota
    fp_state = _get_fast_path_status()
    if not fp_state["enabled"]:
        elapsed_ms = round((time.perf_counter() - start_t) * 1000, 2)
        if not has_tmdb_api_key():
            return jsonify({
                "status": "error",
                "error_code": "FAST_PATH_UNAVAILABLE",
                "query": query,
                "source": "cache_miss",
                "latency_ms": elapsed_ms,
                "message": "Fast-Path TMDb lookup is disabled because TMDB_API_KEY is not configured.",
            }), 503
        return jsonify({
            "status": "success",
            "query": query,
            "source": "cache_miss",
            "count": 0,
            "latency_ms": elapsed_ms,
            "results": [],
            "notice": f"Fast-Path is disabled: {fp_state['reason']}",
        }), 200

    if not check_fast_path_rate_limit():
        elapsed_ms = round((time.perf_counter() - start_t) * 1000, 2)
        return jsonify({
            "status": "success",
            "query": query,
            "source": "cache_miss",
            "count": 0,
            "latency_ms": elapsed_ms,
            "results": [],
            "notice": "Fast-Path rate limit reached (10 calls/min). Please try again shortly.",
        }), 200

    try:
        fetched_movie = fetch_and_cache_movie_on_demand(
            query,
            timeout=FAST_PATH_TIMEOUT_SECONDS,
            retries=FAST_PATH_RETRIES,
        )
        elapsed_ms = round((time.perf_counter() - start_t) * 1000, 2)
        if fetched_movie:
            candidate = serialize_movie(fetched_movie, recommendable=False)
            movie_id_int = candidate["movieId"]
            if movie_id_int and recommender.find_movie_index(movie_id_int) is None:
                with _fast_path_ids_lock:
                    fast_path_movie_ids.add(movie_id_int)
            elif movie_id_int:
                candidate["recommendable"] = True

            return jsonify({
                "status": "success",
                "query": query,
                "source": "on_demand_fast_path",
                "count": 1,
                "latency_ms": elapsed_ms,
                "notice": (
                    "Movie fetched dynamically from TMDb and queued into Bronze storage. "
                    "Recommendations will be available after the next pipeline refresh."
                ),
                "results": [candidate],
            }), 200
    except RuntimeError as e:
        elapsed_ms = round((time.perf_counter() - start_t) * 1000, 2)
        app.logger.warning("Fast-Path unavailable: %s", sanitize_log_message(str(e)))
        return jsonify({
            "status": "error",
            "error_code": "FAST_PATH_UNAVAILABLE",
            "query": query,
            "source": "cache_miss",
            "latency_ms": elapsed_ms,
            "message": "Fast-Path TMDb lookup is unavailable: TMDB_API_KEY is not configured.",
        }), 503
    except Exception as e:
        elapsed_ms = round((time.perf_counter() - start_t) * 1000, 2)
        app.logger.exception("Fast-Path fetch failed: %s", sanitize_log_message(str(e)))
        return jsonify({
            "status": "success",
            "query": query,
            "source": "cache_miss",
            "count": 0,
            "latency_ms": elapsed_ms,
            "results": [],
            "notice": "Fast-Path TMDb lookup failed or timed out. Please try again later.",
        }), 200

    elapsed_ms = round((time.perf_counter() - start_t) * 1000, 2)
    return jsonify({
        "status": "success",
        "query": query,
        "source": "cache_miss",
        "count": 0,
        "latency_ms": elapsed_ms,
        "results": [],
    }), 200


# -------------------------------------------------------------
# 3. MOVIE RECOMMENDATION ENDPOINT
# -------------------------------------------------------------
@app.route("/api/recommend/<int:movie_id>", methods=["GET"])
def get_recommendations(movie_id: int):
    """
    Computes top-k recommendations for a given movie_id using sparse TF-IDF Cosine Similarity.
    Supports sort_by='final' (0.90 Sim + 0.08 Rating + 0.02 Pop) or 'similarity' (100% content).
    Returns HTTP 404 with NOT_IN_MODEL_YET for Fast-Path movies not yet in the TF-IDF matrix.
    """
    try:
        top_k = int(request.args.get("top_k", 10))
        top_k = max(1, min(top_k, 30))
    except ValueError:
        top_k = 10

    sort_by = request.args.get("sort_by", "final").strip().lower()
    if sort_by not in ("final", "similarity"):
        sort_by = "final"

    target_idx = recommender.find_movie_index(movie_id)
    if target_idx is None:
        with _fast_path_ids_lock:
            is_pending = movie_id in fast_path_movie_ids
        if is_pending:
            return jsonify({
                "status": "error",
                "error_code": "NOT_IN_MODEL_YET",
                "movieId": movie_id,
                "message": (
                    f"Movie ID {movie_id} was recently fetched via Fast-Path and is not in the "
                    "TF-IDF recommendation index yet. Recommendations will be available after the next pipeline refresh."
                ),
            }), 404
        return jsonify({
            "status": "error",
            "error_code": "MOVIE_NOT_FOUND",
            "movieId": movie_id,
            "message": f"Movie with ID {movie_id} was not found in the Gold feature catalog.",
            "hint": "Use /api/search?q=... to find valid movie IDs.",
        }), 404

    target_movie = recommender.movies_df.iloc[target_idx]
    recs = recommender.recommend(movie_id, top_k=top_k, sort_by=sort_by)

    query_latency_ms = recs[0]["query_time_ms"] if recs else 0.0

    return jsonify({
        "status": "success",
        "target_movie": serialize_movie(target_movie, recommendable=True),
        "strategy": {
            "sort_by": sort_by,
            "weights": "0.90 Sim + 0.08 Rating + 0.02 Pop"
            if sort_by == "final"
            else "100% Pure Cosine Similarity",
        },
        "query_latency_ms": query_latency_ms,
        "recommendations_count": len(recs),
        "recommendations": recs,
    }), 200


# -------------------------------------------------------------
# 4. SENTIMENT ANALYSIS ENDPOINT
# -------------------------------------------------------------
@app.route("/api/sentiment", methods=["POST"])
def analyze_sentiment():
    """
    Analyzes movie review sentiment using TF-IDF (negation-preserving Variant B) + Balanced Logistic Regression.
    Computes probabilities in a single forward pass with confidence and short-text guards.
    """
    data = request.get_json(silent=True)
    if not data or not isinstance(data, dict):
        return jsonify({
            "status": "error",
            "error_code": "INVALID_JSON",
            "message": "Invalid JSON payload. Body must be a JSON object.",
        }), 400

    raw_text = data.get("review_text") if "review_text" in data else data.get("text")
    if raw_text is None:
        return jsonify({
            "status": "error",
            "error_code": "MISSING_TEXT",
            "message": "Missing 'review_text' or 'text' field in JSON request body.",
        }), 400

    if not isinstance(raw_text, str):
        return jsonify({
            "status": "error",
            "error_code": "INVALID_TEXT_TYPE",
            "message": "Field 'review_text' / 'text' must be a string.",
        }), 400

    review_text = raw_text.strip()
    if not review_text:
        return jsonify({
            "status": "error",
            "error_code": "EMPTY_TEXT",
            "message": "Review text must not be empty.",
        }), 400

    if len(review_text) > MAX_SENTIMENT_TEXT_LEN:
        return jsonify({
            "status": "error",
            "error_code": "TEXT_TOO_LONG",
            "message": f"Review text must not exceed {MAX_SENTIMENT_TEXT_LEN} characters.",
        }), 400

    start_t = time.perf_counter()

    # Single forward pass: predict_proba -> derive class via classes_[argmax]
    probs = sentiment_pipeline.predict_proba([review_text])[0]
    classes = list(sentiment_pipeline.classes_)
    neg_idx = classes.index(0)
    pos_idx = classes.index(1)
    p_neg = float(probs[neg_idx])
    p_pos = float(probs[pos_idx])

    pred = int(classes[int(np.argmax(probs))])
    pred_label = "positive" if pred == 1 else "negative"

    # Confidence calculation: margin between positive and negative probabilities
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

    word_count = len(review_text.split())
    short_text_warning = None
    if word_count < MIN_SENTIMENT_WORD_COUNT:
        short_text_warning = (
            f"Input is short ({word_count} words < {MIN_SENTIMENT_WORD_COUNT} words). "
            "The model was trained on reviews with at least 10 words; short negation phrases may be less reliable."
        )

    elapsed_ms = round((time.perf_counter() - start_t) * 1000, 2)

    response = {
        "status": "success",
        "predicted_sentiment": pred_label,
        "label_id": pred,
        "confidence": confidence,
        "word_count": word_count,
        "probabilities": {
            "positive": round(p_pos, 4),
            "negative": round(p_neg, 4),
        },
        "latency_ms": elapsed_ms,
    }
    if warning:
        response["warning"] = warning
    if short_text_warning:
        response["short_text_warning"] = short_text_warning

    return jsonify(response), 200


if __name__ == "__main__":
    host = os.getenv("API_HOST", "127.0.0.1")
    port = int(os.getenv("API_PORT", 5000))
    print(f"Starting Serving API on http://{host}:{port}...", flush=True)
    app.run(host=host, port=port, debug=False)
