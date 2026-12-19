"""
HTTP Latency Benchmark Script for the Movie Lakehouse Serving API.
Runs warmup requests followed by N timed calls against /api/recommend, /api/search,
and /api/sentiment, writing median & p95 latency metrics to JSON.

Usage:
    python tools/benchmark_api.py --base-url http://127.0.0.1:5000 --calls 100 --warmup 5
"""

import argparse
import json
import os
import time
import urllib.request
import numpy as np

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_OUT = os.path.join(PROJECT_ROOT, "tests", "baselines", "api_latency_benchmark.json")


def _get_json(url: str, timeout: float = 10.0) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _post_json(url: str, payload: dict, timeout: float = 10.0) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_benchmark(base_url: str, calls: int = 100, warmup: int = 5, movie_id: int = 155) -> dict:
    base = base_url.rstrip("/")
    sample_review = {
        "review_text": (
            "An absolute masterpiece with stunning visuals, incredible cinematography, "
            "and brilliant acting."
        )
    }

    for _ in range(warmup):
        _get_json(f"{base}/api/recommend/{movie_id}?top_k=10")
        _get_json(f"{base}/api/search?q=batman&limit=10")
        _post_json(f"{base}/api/sentiment", sample_review)

    rec_http, rec_internal, search_http, sent_http = [], [], [], []
    for _ in range(calls):
        t0 = time.perf_counter()
        br = _get_json(f"{base}/api/recommend/{movie_id}?top_k=10")
        rec_http.append((time.perf_counter() - t0) * 1000.0)
        rec_internal.append(float(br.get("query_latency_ms", 0.0)))

        t0 = time.perf_counter()
        _get_json(f"{base}/api/search?q=batman&limit=10")
        search_http.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        _post_json(f"{base}/api/sentiment", sample_review)
        sent_http.append((time.perf_counter() - t0) * 1000.0)

    return {
        "base_url": base,
        "warmup_calls": warmup,
        "timed_calls": calls,
        "movie_id": movie_id,
        "recommend_internal_median_ms": round(float(np.median(rec_internal)), 3),
        "recommend_internal_p95_ms": round(float(np.percentile(rec_internal, 95)), 3),
        "recommend_http_median_ms": round(float(np.median(rec_http)), 3),
        "recommend_http_p95_ms": round(float(np.percentile(rec_http, 95)), 3),
        "search_http_median_ms": round(float(np.median(search_http)), 3),
        "search_http_p95_ms": round(float(np.percentile(search_http, 95)), 3),
        "sentiment_http_median_ms": round(float(np.median(sent_http)), 3),
        "sentiment_http_p95_ms": round(float(np.percentile(sent_http, 95)), 3),
    }


def main():
    parser = argparse.ArgumentParser(description="Benchmark Serving API latency over HTTP.")
    parser.add_argument("--base-url", default="http://127.0.0.1:5000")
    parser.add_argument("--calls", type=int, default=100)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--movie-id", type=int, default=155)
    parser.add_argument("--output", default=DEFAULT_OUT)
    args = parser.parse_args()

    result = run_benchmark(args.base_url, calls=args.calls, warmup=args.warmup, movie_id=args.movie_id)
    print(json.dumps(result, indent=2))

    if args.output:
        os.makedirs(os.path.dirname(args.output), exist_ok=True)
        existing = {}
        if os.path.exists(args.output):
            try:
                with open(args.output, "r", encoding="utf-8") as f:
                    existing = json.load(f)
            except Exception:
                existing = {}
        existing["latest_run"] = result
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(existing, f, indent=2)
        print(f"Saved benchmark to: {args.output}")


if __name__ == "__main__":
    main()
