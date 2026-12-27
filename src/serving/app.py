"""
Movie Lakehouse Serving Tier - REST API Backend & Static Web UI (v2).
Provides:
  - Static Web UI: GET / and Privacy Notice: GET /privacy
  - Health & Observability: GET /api/health (model_version, data_timestamp, refresh_status)
  - Movie Search & Fast-Path: GET /api/search?q=... (per-IP rate limiting, FAST_PATH_ALLOW_WRITE)
  - Item-to-Item Recommendations: GET /api/recommend/<int:movie_id>
  - Hybrid Personal Recommendations: GET /api/recommend/personal (cold-start fallback + user taste profile)
  - Anonymous User Preferences (SQLite): GET /api/user/state, POST /api/feedback, POST /api/watchlist,
    POST /api/impressions, DELETE /api/user/me
  - Sentiment Analysis (Variant B): POST /api/sentiment
  - Zero-Downtime Hot Reload: POST /api/admin/reload (token-protected)
"""

import os
import sys
import json
import hmac
import time
import uuid
import threading
from urllib.parse import urlparse
import joblib
import numpy as np
import pandas as pd
from typing import Dict, List, Set, Tuple
from flask import Flask, request, jsonify, send_from_directory, g
from flask_cors import CORS
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

# Resolve paths
SERVING_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(SERVING_DIR, "..", ".."))
STATIC_DIR = os.path.join(SERVING_DIR, "static")
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src", "models"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src", "ingestion"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src", "pipeline"))
sys.path.insert(0, SERVING_DIR)

from train_recommendation import MovieRecommender, ITEM_TO_ITEM_WEIGHTS, PERSONAL_HYBRID_WEIGHTS
from on_demand_ingest import (
    fetch_and_cache_movie_on_demand,
    is_bronze_mounted,
    FAST_PATH_TIMEOUT_SECONDS,
    FAST_PATH_RETRIES,
)
from pipeline_lock import PipelineLockBusyError
from tmdb_client import has_tmdb_api_key, sanitize_log_message
from user_store import UserStore

# Initialize Flask application
app = Flask(__name__, static_folder=STATIC_DIR, static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # 64 KB max request body

# Trust X-Forwarded-For / X-Forwarded-Proto ONLY from an explicit number of reverse proxies (e.g. 1 behind Caddy).
# Default 0: ignore X-Forwarded-For completely so direct clients cannot spoof their IP.
TRUSTED_PROXY_COUNT = max(0, int(os.getenv("TRUSTED_PROXY_COUNT", "0")))
if TRUSTED_PROXY_COUNT > 0:
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=TRUSTED_PROXY_COUNT,
        x_proto=TRUSTED_PROXY_COUNT,
        x_host=TRUSTED_PROXY_COUNT,
    )

# Configure CORS from environment (default: same-origin since UI is served from /)
cors_origins_env = os.getenv("CORS_ORIGINS", "").strip()
if cors_origins_env:
    origins = [o.strip() for o in cors_origins_env.split(",") if o.strip()]
    CORS(app, resources={r"/api/*": {"origins": origins if origins != ["*"] else "*"}})

# Global State & Constants
SERVER_START_TIME = time.time()
APP_VERSION = os.getenv("APP_VERSION", "v2.0")
MODELS_DIR = os.getenv("MODELS_DIR", os.path.join(PROJECT_ROOT, "models"))
USER_DB_PATH = os.getenv("USER_DB_PATH", os.path.join(PROJECT_ROOT, "data", "user", "users.db"))
MAX_SEARCH_QUERY_LEN = 100
MAX_BATCH_MOVIE_IDS = 50
MAX_SENTIMENT_TEXT_LEN = 5000
MIN_SENTIMENT_WORD_COUNT = 10
USER_COOKIE_NAME = "ml_uid"
CSP_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' https://image.tmdb.org data:; connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
)

# Thread-safe per-IP rate limiters:
# 1. Global API limiter (all /api/* routes, separate read/write buckets, env-configurable)
API_READ_RATE_LIMIT_PER_MINUTE = int(os.getenv("API_READ_RATE_LIMIT_PER_MIN", "120"))
API_WRITE_RATE_LIMIT_PER_MINUTE = int(os.getenv("API_WRITE_RATE_LIMIT_PER_MIN", "30"))
API_NEW_USERS_PER_IP_PER_HOUR = int(os.getenv("API_NEW_USERS_PER_IP_PER_HOUR", "30"))
USER_MAX_FEEDBACK = int(os.getenv("USER_MAX_FEEDBACK", "200"))
USER_MAX_WATCHLIST = int(os.getenv("USER_MAX_WATCHLIST", "200"))
USER_MAX_IMPRESSIONS = int(os.getenv("USER_MAX_IMPRESSIONS", "1000"))
USER_RETENTION_DAYS = int(os.getenv("USER_RETENTION_DAYS", "365"))

# 2. On-Demand Fast-Path limiter (Max 10 calls/min per IP)
FAST_PATH_RATE_LIMIT_PER_MINUTE = 10
_rate_limit_lock = threading.Lock()
fast_path_call_history: List[float] = []  # kept for backward-compat with existing tests
fast_path_calls_by_ip: Dict[str, List[float]] = {}
api_read_calls_by_ip: Dict[str, List[float]] = {}
api_write_calls_by_ip: Dict[str, List[float]] = {}
new_users_by_ip: Dict[str, List[float]] = {}
_last_retention_purge_ts: float = 0.0

# Thread-safe tracking of movie IDs fetched via Fast-Path (not yet in TF-IDF matrix)
_fast_path_ids_lock = threading.Lock()
fast_path_movie_ids: Set[int] = set()

# Thread-safe model reference lock for zero-downtime hot reload
_model_lock = threading.RLock()

# Anonymous SQLite user preference store (lazily initialized on first use — zero disk writes on import)
_user_store_lock = threading.Lock()
user_store = None


def get_user_store() -> UserStore:
    global user_store
    if user_store is None:
        with _user_store_lock:
            if user_store is None:
                db_path = os.getenv("USER_DB_PATH", USER_DB_PATH)
                user_store = UserStore(db_path)
    return user_store


def _log_event(event: str, **fields) -> None:
    payload = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "event": event,
    }
    for k, v in fields.items():
        payload[k] = sanitize_log_message(str(v)) if isinstance(v, str) else v
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def _load_json_if_exists(path: str) -> dict:
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def _load_all_models(models_dir: str) -> Tuple[MovieRecommender, pd.Series, object, dict, str]:
    tfidf_path = os.path.join(models_dir, "recommender_tfidf.joblib")
    index_path = os.path.join(models_dir, "recommender_index.joblib")
    sentiment_path = os.path.join(models_dir, "sentiment_pipeline.joblib")
    sentiment_metrics_path = os.path.join(models_dir, "sentiment_metrics.json")

    if not os.path.exists(tfidf_path) or not os.path.exists(index_path):
        raise FileNotFoundError("Missing recommender artifacts. Ensure train_recommendation.py has been run.")
    if not os.path.exists(sentiment_path):
        raise FileNotFoundError(f"Missing sentiment model: {sentiment_path}")

    tfidf_artifact = joblib.load(tfidf_path)
    df_inf = joblib.load(index_path)
    dense_path = os.path.join(models_dir, "recommender_dense_fp16.npy")
    dense_emb = None
    if os.path.exists(dense_path):
        cand_dense = np.load(dense_path)
        if cand_dense.shape[0] == len(df_inf):
            dense_emb = cand_dense
    rec_obj = MovieRecommender(
        vectorizer=tfidf_artifact["vectorizer"],
        tfidf_matrix=tfidf_artifact["tfidf_matrix"],
        movies_df=df_inf,
        dense_embeddings=dense_emb,
    )
    titles_l = rec_obj.movies_df["title"].fillna("").astype(str).str.lower()
    sent_pipe = joblib.load(sentiment_path)
    sent_meta = _load_json_if_exists(sentiment_metrics_path)
    reg = _load_json_if_exists(os.path.join(models_dir, "registry.json"))
    active_ver = reg.get("active_version", "v1.0-thesis")

    # Warmup before swapping into live serving references
    _ = sent_pipe.predict_proba(["warmup review sentence"])
    if len(rec_obj.movies_df) > 0:
        _ = rec_obj.recommend(int(rec_obj.movies_df.iloc[0]["id"]), top_k=1)

    return rec_obj, titles_l, sent_pipe, sent_meta, active_ver


print("Initializing Movie Serving Platform...", flush=True)
recommender, _titles_lower, sentiment_pipeline, sentiment_metadata, active_model_version = _load_all_models(MODELS_DIR)
print(f"Recommender Ready: Catalog size = {len(recommender.movies_df)} movies.", flush=True)
print("Sentiment Classifier Ready. Inference Engines Warmed Up.", flush=True)


def reload_models(models_dir: str = None) -> dict:
    """Thread-safely loads and warms up new model artifacts, then swaps references atomically."""
    global recommender, _titles_lower, sentiment_pipeline, sentiment_metadata, active_model_version
    target_dir = models_dir or MODELS_DIR
    new_rec, new_titles, new_sent, new_meta, new_ver = _load_all_models(target_dir)
    with _model_lock:
        recommender = new_rec
        _titles_lower = new_titles
        sentiment_pipeline = new_sent
        sentiment_metadata = new_meta
        active_model_version = new_ver
        # Clear any pending Fast-Path IDs that have now been indexed into the new model
        with _fast_path_ids_lock:
            resolved = {mid for mid in fast_path_movie_ids if recommender.find_movie_index(mid) is not None}
            fast_path_movie_ids.difference_update(resolved)
    _log_event("models_reloaded", version=active_model_version, catalog_size=len(recommender.movies_df))
    return {"active_version": active_model_version, "catalog_size": len(recommender.movies_df)}


# -------------------------------------------------------------
# SHARED HELPERS & ANONYMOUS COOKIE IDENTITY
# -------------------------------------------------------------
def _get_or_create_user_id() -> str:
    uid = request.cookies.get(USER_COOKIE_NAME, "").strip()
    if uid and len(uid) <= 64:
        g._set_uid_cookie = False
        return uid
    new_uid = str(uuid.uuid4())
    g._set_uid_cookie = True
    g._new_uid = new_uid
    return new_uid


@app.after_request
def _attach_user_cookie(response):
    force_secure = os.getenv("FORCE_SECURE_COOKIE", "false").strip().lower() in ("1", "true", "yes")
    is_secure = bool(request.is_secure or force_secure)
    if getattr(g, "_clear_uid_cookie", False):
        response.delete_cookie(USER_COOKIE_NAME, path="/", samesite="Lax", secure=is_secure)
    elif getattr(g, "_set_uid_cookie", False) and getattr(g, "_new_uid", None):
        response.set_cookie(
            USER_COOKIE_NAME,
            g._new_uid,
            max_age=365 * 24 * 3600,
            httponly=True,
            samesite="Lax",
            secure=is_secure,
            path="/",
        )
    return response


def _get_client_ip() -> str:
    """
    Returns the client IP from request.remote_addr.
    When behind a trusted reverse proxy (e.g. Caddy), set TRUSTED_PROXY_COUNT=1 so
    Werkzeug ProxyFix safely strips only the rightmost trusted proxy hop.
    Direct clients cannot spoof X-Forwarded-For when TRUSTED_PROXY_COUNT=0.
    """
    return (request.remote_addr or "127.0.0.1").strip()


def _verify_same_origin_csrf():
    """
    Defends cookie-authenticated mutating endpoints against cross-site request forgery:
    if Origin or Referer is present, its host must match request.host (or allowed CORS_ORIGINS).
    Origin: null (sandboxed iframe / data: URL / file://) is explicitly rejected with 403.
    Returns a (response, 403) tuple on mismatch, or None if valid.
    """
    allowed_hosts = {request.host.lower()}
    if cors_origins_env:
        for orig in cors_origins_env.split(","):
            parsed = urlparse(orig.strip())
            if parsed.netloc:
                allowed_hosts.add(parsed.netloc.lower())

    origin = request.headers.get("Origin", "").strip()
    referer = request.headers.get("Referer", "").strip()
    if origin.lower() == "null":
        return jsonify({
            "status": "error",
            "error_code": "CSRF_ORIGIN_MISMATCH",
            "message": "Null origin state-changing request rejected.",
        }), 403

    check_header = origin or referer
    if check_header:
        parsed = urlparse(check_header)
        if not parsed.netloc or parsed.netloc.lower() not in allowed_hosts:
            return jsonify({
                "status": "error",
                "error_code": "CSRF_ORIGIN_MISMATCH",
                "message": "Cross-origin state-changing request rejected.",
            }), 403
    return None


_last_rate_limit_cleanup_ts = 0.0
RATE_LIMIT_INACTIVE_TTL_SECONDS = 600.0  # Prune IPs inactive > 10 minutes


def _prune_inactive_rate_limit_ips(now: float, force: bool = False) -> int:
    """
    Prunes inactive IP entries from all in-memory rate-limit dicts.
    Caller MUST hold _rate_limit_lock. Returns count of removed IP entries.
    """
    global _last_rate_limit_cleanup_ts
    if not force and (now - _last_rate_limit_cleanup_ts) < 60.0:
        return 0
    _last_rate_limit_cleanup_ts = now
    removed = 0
    for bucket, ttl in (
        (api_read_calls_by_ip, RATE_LIMIT_INACTIVE_TTL_SECONDS),
        (api_write_calls_by_ip, RATE_LIMIT_INACTIVE_TTL_SECONDS),
        (fast_path_calls_by_ip, RATE_LIMIT_INACTIVE_TTL_SECONDS),
        (new_users_by_ip, 3600.0),
    ):
        stale_ips = [ip for ip, hist in bucket.items() if not hist or (now - max(hist)) > ttl]
        for ip in stale_ips:
            del bucket[ip]
            removed += 1
    return removed


@app.before_request
def _enforce_global_api_rate_limit():
    """Applies per-IP sliding-window rate limits (separate read/write buckets) to ALL /api/* routes."""
    if not request.path.startswith("/api/"):
        return None
    ip = _get_client_ip()
    is_write = request.method in ("POST", "PUT", "PATCH", "DELETE")
    read_limit = int(os.getenv("API_READ_RATE_LIMIT_PER_MIN", str(API_READ_RATE_LIMIT_PER_MINUTE)))
    write_limit = int(os.getenv("API_WRITE_RATE_LIMIT_PER_MIN", str(API_WRITE_RATE_LIMIT_PER_MINUTE)))
    limit = write_limit if is_write else read_limit
    bucket_map = api_write_calls_by_ip if is_write else api_read_calls_by_ip
    scope = "write" if is_write else "read"

    now = time.time()
    with _rate_limit_lock:
        _prune_inactive_rate_limit_ips(now)
        hist = [t for t in bucket_map.get(ip, []) if now - t < 60.0]
        if len(hist) >= limit:
            bucket_map[ip] = hist
            resp = jsonify({
                "status": "error",
                "error_code": "RATE_LIMIT_EXCEEDED",
                "scope": scope,
                "limit_per_minute": limit,
                "message": f"Rate limit exceeded ({limit} {scope} requests/min per IP). Please retry later.",
            })
            resp.status_code = 429
            resp.headers["Retry-After"] = "60"
            return resp
        hist.append(now)
        bucket_map[ip] = hist
    return None


@app.after_request
def _apply_security_headers(response):
    """Applies strict CSP (env-toggleable, default enabled) and standard security headers."""
    enable_csp = os.getenv("ENABLE_CSP_HEADER", "true").strip().lower() not in ("0", "false", "no", "off")
    if enable_csp and "Content-Security-Policy" not in response.headers:
        response.headers["Content-Security-Policy"] = CSP_POLICY
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    # HSTS ONLY when Flask sees a genuine HTTPS request (request.is_secure after trusted ProxyFix)
    if request.is_secure and "Strict-Transport-Security" not in response.headers:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


def _check_new_user_ip_quota(uid: str):
    """Limits new anonymous user creations per IP per hour and triggers daily 365-day inactive purge."""
    global _last_retention_purge_ts
    store = get_user_store()
    now = time.time()
    # Opportunistic retention cleanup (at most once per 24h)
    if now - _last_retention_purge_ts > 86400.0:
        _last_retention_purge_ts = now
        try:
            store.purge_inactive_users(int(os.getenv("USER_RETENTION_DAYS", str(USER_RETENTION_DAYS))))
        except Exception:
            pass

    if store.user_exists(uid):
        return None

    ip = _get_client_ip()
    limit = int(os.getenv("API_NEW_USERS_PER_IP_PER_HOUR", str(API_NEW_USERS_PER_IP_PER_HOUR)))
    with _rate_limit_lock:
        hist = [t for t in new_users_by_ip.get(ip, []) if now - t < 3600.0]
        if len(hist) >= limit:
            new_users_by_ip[ip] = hist
            resp = jsonify({
                "status": "error",
                "error_code": "NEW_USER_RATE_LIMIT_EXCEEDED",
                "limit_per_hour": limit,
                "message": f"Too many new anonymous sessions created from this IP ({limit}/hour).",
            })
            resp.status_code = 429
            resp.headers["Retry-After"] = "3600"
            return resp
        hist.append(now)
        new_users_by_ip[ip] = hist
    return None


def _validate_movie_in_catalog(movie_id: int):
    with _model_lock:
        in_cat = recommender.find_movie_index(movie_id) is not None
    if not in_cat:
        return jsonify({
            "status": "error",
            "error_code": "MOVIE_ID_NOT_IN_CATALOG",
            "message": f"Movie ID {movie_id} does not exist in the active catalog.",
        }), 400
    return None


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
    genres_raw = row.get("genres_clean") if "genres_clean" in row else row.get("genres", "")
    lang_raw = row.get("original_language") if "original_language" in row else row.get("language", "")
    mt_raw = _safe_str(row.get("media_type", "movie")).lower()
    media_type = mt_raw if mt_raw in ("movie", "tv") else "movie"
    return {
        "movieId": _safe_int(row.get("id") if "id" in row else row.get("movieId"), 0),
        "media_type": media_type,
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


def _is_fast_path_write_allowed() -> bool:
    return os.getenv("FAST_PATH_ALLOW_WRITE", "true").strip().lower() not in ("0", "false", "no")


def _get_fast_path_status() -> dict:
    if not _is_fast_path_write_allowed():
        return {
            "enabled": False,
            "status": "DISABLED",
            "allow_write": False,
            "reason": "Fast-Path disk writes are disabled in public mode (FAST_PATH_ALLOW_WRITE=false).",
        }
    if not has_tmdb_api_key():
        return {
            "enabled": False,
            "status": "DISABLED",
            "allow_write": True,
            "reason": "TMDB_API_KEY is not configured.",
        }
    if not is_bronze_mounted():
        return {
            "enabled": False,
            "status": "DISABLED",
            "allow_write": True,
            "reason": "Bronze storage (data/raw/movies_metadata.csv) is not mounted.",
        }
    return {"enabled": True, "status": "ENABLED", "allow_write": True, "reason": None}


def _prune_and_count_fast_path_calls() -> int:
    with _rate_limit_lock:
        now = time.time()
        fast_path_call_history[:] = [t for t in fast_path_call_history if now - t < 60.0]
        for ip in list(fast_path_calls_by_ip.keys()):
            kept = [t for t in fast_path_calls_by_ip[ip] if now - t < 60.0]
            if kept:
                fast_path_calls_by_ip[ip] = kept
            else:
                del fast_path_calls_by_ip[ip]
        return sum(len(v) for v in fast_path_calls_by_ip.values())


def check_fast_path_rate_limit(client_ip: str = None) -> bool:
    """Thread-safe per-IP sliding-window rate limiter (10 calls/min per IP)."""
    ip = client_ip or _get_client_ip()
    with _rate_limit_lock:
        now = time.time()
        fast_path_call_history[:] = [t for t in fast_path_call_history if now - t < 60.0]
        hist = [t for t in fast_path_calls_by_ip.get(ip, []) if now - t < 60.0]
        if len(hist) >= FAST_PATH_RATE_LIMIT_PER_MINUTE:
            fast_path_calls_by_ip[ip] = hist
            return False
        hist.append(now)
        fast_path_calls_by_ip[ip] = hist
        fast_path_call_history.append(now)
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
# 0. STATIC WEB UI & PRIVACY PAGE
# -------------------------------------------------------------
@app.route("/", methods=["GET"])
def serve_index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/privacy", methods=["GET"])
def serve_privacy():
    return send_from_directory(STATIC_DIR, "privacy.html")


@app.route("/favicon.ico", methods=["GET"])
def serve_favicon():
    return send_from_directory(STATIC_DIR, "favicon.svg", mimetype="image/svg+xml")


# -------------------------------------------------------------
# 1. HEALTH CHECK ENDPOINT (EXTENDED FOR V2 OBSERVABILITY)
# -------------------------------------------------------------
@app.route("/api/health", methods=["GET"])
def health_check():
    uptime_sec = round(time.time() - SERVER_START_TIME, 2)
    fp_state = _get_fast_path_status()
    recent_calls = _prune_and_count_fast_path_calls()

    with _model_lock:
        rec_ref = recommender
        sent_meta = sentiment_metadata
        mod_ver = active_model_version

    gold_manifest = _load_json_if_exists(os.path.join(PROJECT_ROOT, "data", "gold", "gold_manifest.json"))
    refresh_status = _load_json_if_exists(os.path.join(MODELS_DIR, "refresh_status.json"))

    # Compute data age in seconds from last_refresh_success_at (or Gold manifest timestamp)
    last_success_ts = (refresh_status or {}).get("last_success_at") or gold_manifest.get("timestamp")
    data_age_seconds = None
    if isinstance(last_success_ts, str) and last_success_ts:
        try:
            from datetime import datetime, timezone
            dt_ts = datetime.fromisoformat(last_success_ts.replace("Z", "+00:00"))
            data_age_seconds = round(max(0.0, (datetime.now(timezone.utc) - dt_ts).total_seconds()), 1)
        except ValueError:
            data_age_seconds = None

    clean_m = sent_meta.get("clean_test") or sent_meta
    sentiment_info = {
        "status": "LOADED",
        "variant": sent_meta.get("variant_name", "unknown"),
        "algorithm": sent_meta.get("model_type", "TF-IDF + Balanced Logistic Regression"),
        "evaluation_scope": sent_meta.get("evaluation_scope", "clean_test"),
        "clean_test_metrics": {
            "accuracy": clean_m.get("accuracy"),
            "balanced_accuracy": clean_m.get("balanced_accuracy"),
            "macro_f1": clean_m.get("macro_f1"),
            "roc_auc": clean_m.get("roc_auc"),
        },
    }

    fp_payload = {
        "status": fp_state["status"],
        "allow_write": fp_state["allow_write"],
        "timeout_seconds": FAST_PATH_TIMEOUT_SECONDS,
        "retries": FAST_PATH_RETRIES,
        "rate_limit_per_minute_per_ip": FAST_PATH_RATE_LIMIT_PER_MINUTE,
        "rate_limit_per_minute": FAST_PATH_RATE_LIMIT_PER_MINUTE,
        "calls_in_last_minute": recent_calls,
    }
    if fp_state["reason"]:
        fp_payload["disabled_reason"] = fp_state["reason"]

    return jsonify({
        "status": "HEALTHY",
        "service": "Movie Lakehouse Serving API",
        "app_version": APP_VERSION,
        "model_version": mod_ver,
        "data_timestamp": gold_manifest.get("timestamp"),
        "last_refresh_success_at": last_success_ts,
        "last_refresh_status": (refresh_status or {}).get("status", "NEVER_RUN"),
        "data_age_seconds": data_age_seconds,
        "refresh_status": refresh_status or {"status": "NEVER_RUN"},
        "uptime_seconds": uptime_sec,
        "models": {
            "recommender": {
                "status": "LOADED",
                "catalog_size": len(rec_ref.movies_df),
                "features_dimension": rec_ref.tfidf_matrix.shape[1],
                "default_sort_strategy": f"final ({ITEM_TO_ITEM_WEIGHTS[0]:.2f} Sim + {ITEM_TO_ITEM_WEIGHTS[1]:.2f} Rating + {ITEM_TO_ITEM_WEIGHTS[2]:.2f} Pop)",
                "personal_hybrid_strategy": f"{PERSONAL_HYBRID_WEIGHTS[0]:.2f} Sim + {PERSONAL_HYBRID_WEIGHTS[1]:.2f} Bayesian Rating + {PERSONAL_HYBRID_WEIGHTS[2]:.2f} log1p(vote_count)",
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
    media_type_filter = request.args.get("media_type", "").strip().lower()
    if media_type_filter not in ("movie", "tv"):
        media_type_filter = ""
    genre_filter = request.args.get("genre", "").strip().lower()[:40]

    with _model_lock:
        df = recommender.movies_df
        titles_l = _titles_lower
        mask = titles_l.str.contains(q_lower, na=False, regex=False)
        if media_type_filter and "media_type" in df.columns:
            mask = mask & (df["media_type"].fillna("movie").astype(str).str.lower() == media_type_filter)
        if genre_filter and "genres_clean" in df.columns:
            mask = mask & df["genres_clean"].fillna("").astype(str).str.lower().str.contains(genre_filter, na=False, regex=False)
        matches = df[mask]
        if not matches.empty or media_type_filter or genre_filter:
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
            "notice": "Fast-Path rate limit reached (10 calls/min per IP). Please try again shortly.",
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
            with _model_lock:
                in_model = recommender.find_movie_index(movie_id_int) is not None
            if movie_id_int and not in_model:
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
    except PipelineLockBusyError as e:
        elapsed_ms = round((time.perf_counter() - start_t) * 1000, 2)
        app.logger.info("Fast-Path skipped due to maintenance lock: %s", sanitize_log_message(str(e)))
        return jsonify({
            "status": "success",
            "query": query,
            "source": "maintenance_locked",
            "count": 0,
            "latency_ms": elapsed_ms,
            "results": [],
            "notice": "System is currently running a scheduled data refresh (maintenance). Please try again shortly.",
        }), 200
    except RuntimeError as e:
        elapsed_ms = round((time.perf_counter() - start_t) * 1000, 2)
        app.logger.warning("Fast-Path unavailable: %s", sanitize_log_message(str(e)))
        return jsonify({
            "status": "success",
            "query": query,
            "source": "cache_miss",
            "count": 0,
            "latency_ms": elapsed_ms,
            "results": [],
            "notice": "Fast-Path is disabled: TMDB_API_KEY is not configured.",
        }), 200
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


@app.route("/api/movies", methods=["GET"])
def get_movies_by_ids():
    """Batch lookup of up to 50 catalog movies by comma-separated integer IDs."""
    raw_ids = request.args.get("ids", "").strip()
    if not raw_ids:
        return jsonify({
            "status": "error",
            "error_code": "MISSING_MOVIE_IDS",
            "message": "Query parameter 'ids' is required (comma-separated integer IDs, max 50).",
        }), 400

    tokens = [tok.strip() for tok in raw_ids.split(",") if tok.strip()]
    if not tokens:
        return jsonify({
            "status": "error",
            "error_code": "MISSING_MOVIE_IDS",
            "message": "Query parameter 'ids' must contain at least one integer ID.",
        }), 400

    deduped_ids: List[int] = []
    seen: Set[int] = set()
    for tok in tokens:
        try:
            mid = int(tok)
            if mid <= 0:
                raise ValueError("non-positive")
        except ValueError:
            return jsonify({
                "status": "error",
                "error_code": "INVALID_MOVIE_ID",
                "message": f"Invalid movie ID '{tok}'. All IDs must be positive integers.",
            }), 400
        if mid not in seen:
            seen.add(mid)
            deduped_ids.append(mid)

    if len(deduped_ids) > MAX_BATCH_MOVIE_IDS:
        return jsonify({
            "status": "error",
            "error_code": "TOO_MANY_IDS",
            "message": f"At most {MAX_BATCH_MOVIE_IDS} unique movie IDs are allowed per request.",
        }), 400

    results = []
    with _model_lock:
        for mid in deduped_ids:
            idx = recommender.find_movie_index(mid)
            if idx is not None:
                results.append(serialize_movie(recommender.movies_df.iloc[idx], recommendable=True))

    return jsonify({
        "status": "success",
        "count": len(results),
        "results": results,
    }), 200


# -------------------------------------------------------------
# 3. ITEM-TO-ITEM & PERSONAL HYBRID RECOMMENDATION ENDPOINTS
# -------------------------------------------------------------
@app.route("/api/recommend/<int:movie_id>", methods=["GET"])
def get_recommendations(movie_id: int):
    try:
        top_k = int(request.args.get("top_k", 10))
        top_k = max(1, min(top_k, 30))
    except ValueError:
        top_k = 10

    sort_by = request.args.get("sort_by", "final").strip().lower()
    if sort_by not in ("final", "similarity"):
        sort_by = "final"

    with _model_lock:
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
            "weights": (
                f"{ITEM_TO_ITEM_WEIGHTS[0]:.2f} Sim + {ITEM_TO_ITEM_WEIGHTS[1]:.2f} Rating "
                f"+ {ITEM_TO_ITEM_WEIGHTS[2]:.2f} Pop"
            )
            if sort_by == "final"
            else "100% Pure Cosine Similarity",
        },
        "query_latency_ms": query_latency_ms,
        "recommendations_count": len(recs),
        "recommendations": recs,
    }), 200


@app.route("/api/recommend/personal", methods=["GET"])
def get_personal_recommendations():
    """
    Hybrid personal recommendation based on anonymous user's liked/disliked movies.
    Cold-start users (0 likes) gracefully fall back to top quality/popular catalog movies.
    """
    try:
        top_k = int(request.args.get("top_k", 10))
        top_k = max(1, min(top_k, 30))
    except ValueError:
        top_k = 10

    uid = _get_or_create_user_id()
    state = get_user_store().get_user_state(uid)

    with _model_lock:
        recs, strategy = recommender.recommend_for_profile(
            liked_movie_ids=state["likes"],
            disliked_movie_ids=state["dislikes"],
            top_k=top_k,
        )

    query_latency_ms = recs[0]["query_time_ms"] if recs else 0.0
    return jsonify({
        "status": "success",
        "strategy": strategy,
        "weights": (
            f"{PERSONAL_HYBRID_WEIGHTS[0]:.2f} Sim + {PERSONAL_HYBRID_WEIGHTS[1]:.2f} Bayesian Rating "
            f"+ {PERSONAL_HYBRID_WEIGHTS[2]:.2f} log1p(vote_count) (TMDb validation-selected)"
        )
        if strategy == "hybrid_user_profile"
        else "Cold-start quality/popularity fallback",
        "liked_count": len(state["likes"]),
        "disliked_count": len(state["dislikes"]),
        "query_latency_ms": query_latency_ms,
        "recommendations_count": len(recs),
        "recommendations": recs,
    }), 200


# -------------------------------------------------------------
# 4. ANONYMOUS USER FEEDBACK, WATCHLIST & SELF-DELETE ENDPOINTS
# -------------------------------------------------------------
@app.route("/api/user/state", methods=["GET"])
def get_user_state_endpoint():
    uid = _get_or_create_user_id()
    state = get_user_store().get_user_state(uid)
    return jsonify({"status": "success", "user_id_prefix": uid[:8], **state}), 200


@app.route("/api/feedback", methods=["POST"])
def post_feedback():
    csrf_err = _verify_same_origin_csrf()
    if csrf_err:
        return csrf_err
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error", "error_code": "INVALID_JSON", "message": "Body must be a JSON object."}), 400
    movie_id = data.get("movieId") if "movieId" in data else data.get("movie_id")
    action = str(data.get("action", "")).strip().lower()
    if not isinstance(movie_id, int) or isinstance(movie_id, bool) or movie_id <= 0:
        return jsonify({"status": "error", "error_code": "INVALID_MOVIE_ID", "message": "Positive integer 'movieId' required."}), 400
    if action not in ("like", "dislike", "remove"):
        return jsonify({"status": "error", "error_code": "INVALID_ACTION", "message": "Action must be 'like', 'dislike', or 'remove'."}), 400

    store = get_user_store()
    if action == "remove":
        existing_uid = request.cookies.get(USER_COOKIE_NAME, "").strip()
        if not existing_uid or len(existing_uid) > 64 or not store.user_exists(existing_uid):
            return jsonify({
                "status": "success",
                "movieId": movie_id,
                "action": action,
                "likes": [],
                "dislikes": [],
                "watchlist": [],
            }), 200
        store.set_feedback(existing_uid, movie_id, action)
        return jsonify({"status": "success", "movieId": movie_id, "action": action, **store.get_user_state(existing_uid)}), 200

    uid = _get_or_create_user_id()
    cat_err = _validate_movie_in_catalog(movie_id)
    if cat_err:
        return cat_err
    quota_err = _check_new_user_ip_quota(uid)
    if quota_err:
        return quota_err
    max_fb = int(os.getenv("USER_MAX_FEEDBACK", str(USER_MAX_FEEDBACK)))
    if not store.has_feedback(uid, movie_id) and store.count_feedback(uid) >= max_fb:
        return jsonify({
            "status": "error",
            "error_code": "USER_QUOTA_EXCEEDED",
            "message": f"Feedback limit reached ({max_fb} items per user).",
        }), 400
    store.set_feedback(uid, movie_id, action)
    return jsonify({"status": "success", "movieId": movie_id, "action": action, **store.get_user_state(uid)}), 200


@app.route("/api/watchlist", methods=["POST"])
def post_watchlist():
    csrf_err = _verify_same_origin_csrf()
    if csrf_err:
        return csrf_err
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error", "error_code": "INVALID_JSON", "message": "Body must be a JSON object."}), 400
    movie_id = data.get("movieId") if "movieId" in data else data.get("movie_id")
    action = str(data.get("action", "add")).strip().lower()
    if not isinstance(movie_id, int) or isinstance(movie_id, bool) or movie_id <= 0:
        return jsonify({"status": "error", "error_code": "INVALID_MOVIE_ID", "message": "Positive integer 'movieId' required."}), 400
    if action not in ("add", "remove"):
        return jsonify({"status": "error", "error_code": "INVALID_ACTION", "message": "Action must be 'add' or 'remove'."}), 400

    store = get_user_store()
    if action == "remove":
        existing_uid = request.cookies.get(USER_COOKIE_NAME, "").strip()
        if not existing_uid or len(existing_uid) > 64 or not store.user_exists(existing_uid):
            return jsonify({
                "status": "success",
                "movieId": movie_id,
                "action": action,
                "likes": [],
                "dislikes": [],
                "watchlist": [],
            }), 200
        store.set_watchlist(existing_uid, movie_id, action)
        return jsonify({"status": "success", "movieId": movie_id, "action": action, **store.get_user_state(existing_uid)}), 200

    uid = _get_or_create_user_id()
    cat_err = _validate_movie_in_catalog(movie_id)
    if cat_err:
        return cat_err
    quota_err = _check_new_user_ip_quota(uid)
    if quota_err:
        return quota_err
    max_wl = int(os.getenv("USER_MAX_WATCHLIST", str(USER_MAX_WATCHLIST)))
    if not store.has_watchlist(uid, movie_id) and store.count_watchlist(uid) >= max_wl:
        return jsonify({
            "status": "error",
            "error_code": "USER_QUOTA_EXCEEDED",
            "message": f"Watchlist limit reached ({max_wl} items per user).",
        }), 400
    store.set_watchlist(uid, movie_id, action)
    return jsonify({"status": "success", "movieId": movie_id, "action": action, **store.get_user_state(uid)}), 200


@app.route("/api/impressions", methods=["POST"])
def post_impression():
    csrf_err = _verify_same_origin_csrf()
    if csrf_err:
        return csrf_err
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error", "error_code": "INVALID_JSON", "message": "Body must be a JSON object."}), 400
    movie_id = data.get("movieId") if "movieId" in data else data.get("movie_id")
    source = str(data.get("source", "web_ui")).strip() or "web_ui"
    clicked = bool(data.get("clicked", False))
    if not isinstance(movie_id, int) or isinstance(movie_id, bool) or movie_id <= 0:
        return jsonify({"status": "error", "error_code": "INVALID_MOVIE_ID", "message": "Positive integer 'movieId' required."}), 400

    uid = _get_or_create_user_id()
    store = get_user_store()
    cat_err = _validate_movie_in_catalog(movie_id)
    if cat_err:
        return cat_err
    quota_err = _check_new_user_ip_quota(uid)
    if quota_err:
        return quota_err
    max_imp = int(os.getenv("USER_MAX_IMPRESSIONS", str(USER_MAX_IMPRESSIONS)))
    if store.count_impressions(uid) >= max_imp:
        return jsonify({
            "status": "error",
            "error_code": "USER_QUOTA_EXCEEDED",
            "message": f"Impressions limit reached ({max_imp} events per user).",
        }), 400
    store.log_impression(uid, movie_id, source=source, clicked=clicked)
    return jsonify({"status": "success", "logged": True}), 200


@app.route("/api/user/me", methods=["DELETE"])
def delete_my_data():
    csrf_err = _verify_same_origin_csrf()
    if csrf_err:
        return csrf_err
    uid = request.cookies.get(USER_COOKIE_NAME, "").strip()
    deleted = get_user_store().delete_user_data(uid) if uid else False
    g._clear_uid_cookie = True
    return jsonify({"status": "success", "deleted": deleted, "message": "Your anonymous preference data has been erased."}), 200


# -------------------------------------------------------------
# 5. SENTIMENT ANALYSIS ENDPOINT
# -------------------------------------------------------------
@app.route("/api/sentiment", methods=["POST"])
def analyze_sentiment():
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

    with _model_lock:
        probs = sentiment_pipeline.predict_proba([review_text])[0]
        classes = list(sentiment_pipeline.classes_)

    neg_idx = classes.index(0)
    pos_idx = classes.index(1)
    p_neg = float(probs[neg_idx])
    p_pos = float(probs[pos_idx])

    pred = int(classes[int(np.argmax(probs))])
    pred_label = "positive" if pred == 1 else "negative"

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


# -------------------------------------------------------------
# 6. ADMIN HOT-RELOAD ENDPOINT (TOKEN-PROTECTED)
# -------------------------------------------------------------
@app.route("/api/admin/reload", methods=["POST"])
def admin_reload_models():
    expected_token = (os.getenv("ADMIN_RELOAD_TOKEN", "") or os.getenv("ADMIN_API_TOKEN", "")).strip()
    if not expected_token:
        return jsonify({
            "status": "error",
            "error_code": "RELOAD_DISABLED",
            "message": "Hot reload is disabled (ADMIN_RELOAD_TOKEN is not configured).",
        }), 403

    provided = request.headers.get("X-Admin-Token", "").strip()
    if not provided:
        auth_hdr = request.headers.get("Authorization", "").strip()
        if auth_hdr.lower().startswith("bearer "):
            provided = auth_hdr[7:].strip()

    if not provided or not hmac.compare_digest(provided.encode("utf-8"), expected_token.encode("utf-8")):
        return jsonify({
            "status": "error",
            "error_code": "UNAUTHORIZED",
            "message": "Invalid or missing admin reload token.",
        }), 403

    info = reload_models()
    return jsonify({"status": "success", "reloaded": True, **info}), 200


if __name__ == "__main__":
    host = os.getenv("API_HOST", "127.0.0.1")
    port = int(os.getenv("API_PORT", 5000))
    print(f"Starting Serving API on http://{host}:{port}...", flush=True)
    app.run(host=host, port=port, debug=False)
