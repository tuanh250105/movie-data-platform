"""
TMDb API Client Module.
Manages TMDb REST API connections, authentication via .env,
rate-limiting, error retries, configurable timeout, and log sanitization.

Note on concurrency: a single module-level requests.Session is shared across
threads, which is acceptable under the Serving tier's 4-thread / 10 calls/min
Fast-Path rate limit.
"""

import os
import re
import time
import requests
from dotenv import load_dotenv

# Load environment variables from .env (if present)
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ENV_PATH = os.path.join(PROJECT_ROOT, ".env")
load_dotenv(ENV_PATH)

TMDB_API_KEY = os.getenv("TMDB_API_KEY")
TMDB_BASE_URL = os.getenv("TMDB_BASE_URL", "https://api.themoviedb.org/3")

session = requests.Session()

_API_KEY_QUERY_RE = re.compile(r"(api_key=)[^&\s'\"]+", re.IGNORECASE)


def _current_api_key() -> str:
    """Returns the active TMDB_API_KEY from environment or module default."""
    return (os.getenv("TMDB_API_KEY") or TMDB_API_KEY or "").strip()


def has_tmdb_api_key() -> bool:
    """Returns True if a non-empty TMDB_API_KEY is configured."""
    return bool(_current_api_key())


def sanitize_log_message(message: str) -> str:
    """Redacts TMDB_API_KEY and api_key=... query parameters before logging."""
    if not message:
        return ""
    sanitized = str(message)
    key = _current_api_key()
    if key:
        sanitized = sanitized.replace(key, "***")
    sanitized = _API_KEY_QUERY_RE.sub(r"\1***", sanitized)
    return sanitized


def get_tmdb(
    endpoint: str,
    params: dict = None,
    retries: int = 3,
    delay_sec: float = 0.08,
    timeout: float = 10.0,
) -> dict:
    """
    Sends an authenticated GET request to TMDb API with rate limiting,
    configurable timeout, retry logic, and secret-safe error logging.
    Default delay is set to 0.08s for high throughput (~12 req/s) with HTTP 429 backoff.
    """
    api_key = _current_api_key()
    if not api_key:
        raise RuntimeError("TMDB_API_KEY is not set in environment or .env file")

    params = dict(params or {})
    params["api_key"] = api_key
    url = f"{TMDB_BASE_URL}{endpoint}"

    for attempt in range(1, max(1, retries) + 1):
        try:
            if delay_sec > 0:
                time.sleep(delay_sec)
            response = session.get(url, params=params, timeout=timeout)

            if response.status_code == 200:
                return response.json()
            elif response.status_code in (401, 404):
                print(
                    f"TMDb API HTTP {response.status_code} for {endpoint}: "
                    f"{sanitize_log_message(response.text[:100])}"
                )
                return {}
            elif response.status_code == 429:
                try:
                    retry_after = int(response.headers.get("Retry-After", 2))
                except (ValueError, TypeError):
                    retry_after = 2
                print(f"Rate limit hit. Waiting {retry_after}s...")
                time.sleep(retry_after)
            else:
                print(
                    f"TMDb API HTTP {response.status_code} (attempt {attempt}/{retries}) "
                    f"for {endpoint}: {sanitize_log_message(response.text[:100])}"
                )
                time.sleep(delay_sec * attempt)

        except requests.RequestException as e:
            print(
                f"Attempt {attempt}/{retries} failed for {endpoint}: "
                f"{sanitize_log_message(str(e))}"
            )
            if attempt < retries:
                time.sleep(delay_sec * attempt)

    return {}


if __name__ == "__main__":
    print("Testing TMDb Client connection...")
    try:
        res = get_tmdb("/configuration")
        if "images" in res:
            print("TMDb API Authentication Successful.")
            print("Base Image URL:", res["images"]["secure_base_url"])
        else:
            print("TMDb API Authentication Failed. Response:", res)
    except Exception as e:
        print(f"Error testing TMDb Client: {sanitize_log_message(str(e))}")
