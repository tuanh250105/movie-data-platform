"""
Unit & Integration Tests for Tier 4 Serving REST API (Flask test_client).
All Fast-Path TMDb calls are mocked — zero live TMDb requests and zero writes to data/.
"""

import os
import sys
import json
import unittest
from unittest.mock import patch

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SERVING_DIR = os.path.join(PROJECT_ROOT, "src", "serving")
INGESTION_DIR = os.path.join(PROJECT_ROOT, "src", "ingestion")
for p in (SERVING_DIR, INGESTION_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

import app as serving_app
from tmdb_client import sanitize_log_message


class TestServingAPI(unittest.TestCase):
    def setUp(self):
        self.client = serving_app.app.test_client()
        with serving_app._fast_path_ids_lock:
            serving_app.fast_path_movie_ids.clear()
        with serving_app._rate_limit_lock:
            serving_app.fast_path_call_history.clear()

    def test_static_web_ui_served_at_root(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        body = res.get_data(as_text=True)
        self.assertIn('lang="vi"', body)
        self.assertIn('id="search-form"', body)
        self.assertIn("Kho Phim Lakehouse", body)
        self.assertIn("not endorsed or certified by TMDB", body)

    def test_health_endpoint_reports_variant_b_and_clean_metrics(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["status"], "HEALTHY")
        self.assertEqual(data["models"]["recommender"]["status"], "LOADED")
        self.assertEqual(data["models"]["sentiment_classifier"]["variant"], "variant_b")
        self.assertIn("clean_test_metrics", data["models"]["sentiment_classifier"])
        self.assertGreaterEqual(data["models"]["sentiment_classifier"]["clean_test_metrics"]["roc_auc"], 0.89)
        self.assertEqual(data["fast_path_ingest"]["timeout_seconds"], 5.0)
        self.assertEqual(data["fast_path_ingest"]["retries"], 1)

    def test_search_regex_special_chars_do_not_crash(self):
        for bad_q in ["[", "(", "*", "Spider-Man (", ".*?"]:
            with patch.object(serving_app, "has_tmdb_api_key", return_value=False):
                res = self.client.get(f"/api/search?q={bad_q}")
                self.assertEqual(res.status_code, 200)
                self.assertIsInstance(res.get_json(), dict)

    def test_search_valid_match_uses_unified_schema(self):
        res = self.client.get("/api/search?q=batman&limit=5")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["source"], "local_catalog")
        self.assertGreater(data["count"], 0)
        first = data["results"][0]
        for key in ("movieId", "title", "release_year", "genres", "language", "vote_average", "vote_count", "poster_path", "recommendable"):
            self.assertIn(key, first)
        self.assertTrue(first["recommendable"])

    def test_search_validation_errors(self):
        res_empty = self.client.get("/api/search?q=")
        self.assertEqual(res_empty.status_code, 400)
        res_long = self.client.get("/api/search?q=" + ("a" * 101))
        self.assertEqual(res_long.status_code, 400)

    def test_recommend_valid_and_404_json(self):
        res = self.client.get("/api/recommend/155?top_k=5")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["target_movie"]["movieId"], 155)
        self.assertEqual(data["recommendations_count"], 5)
        self.assertIn("poster_path", data["recommendations"][0])
        self.assertIn("vote_count", data["recommendations"][0])

        res_404 = self.client.get("/api/recommend/999999999")
        self.assertEqual(res_404.status_code, 404)
        err = res_404.get_json()
        self.assertEqual(err["error_code"], "MOVIE_NOT_FOUND")

    def test_fast_path_disabled_when_missing_api_key(self):
        with patch.object(serving_app, "has_tmdb_api_key", return_value=False):
            health = self.client.get("/api/health").get_json()
            self.assertEqual(health["fast_path_ingest"]["status"], "DISABLED")

            res = self.client.get("/api/search?q=zzz_nonexistent_movie_xyz_12345")
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertEqual(data["source"], "cache_miss")
            self.assertEqual(data["count"], 0)
            self.assertIn("TMDB_API_KEY", data.get("notice", ""))

    def test_fast_path_mocked_returns_unrecommendable_and_not_in_model_yet(self):
        fake_movie = {
            "id": "88888888",
            "title": "Mock Fast Path Movie",
            "release_date": "2025-07-15",
            "genres": json.dumps([{"id": 28, "name": "Action"}, {"id": 18, "name": "Drama"}]),
            "original_language": "en",
            "vote_average": "7.8",
            "vote_count": "120",
            "popularity": "55.2",
            "poster_path": "/mock.jpg",
        }
        with patch.object(serving_app, "has_tmdb_api_key", return_value=True), \
             patch.object(serving_app, "is_bronze_mounted", return_value=True), \
             patch.object(serving_app, "fetch_and_cache_movie_on_demand", return_value=fake_movie):
            res = self.client.get("/api/search?q=zzz_mock_fast_path_movie")
            self.assertEqual(res.status_code, 200)
            data = res.get_json()
            self.assertEqual(data["source"], "on_demand_fast_path")
            self.assertEqual(data["count"], 1)
            item = data["results"][0]
            self.assertEqual(item["movieId"], 88888888)
            self.assertFalse(item["recommendable"])
            self.assertEqual(item["genres"], "Action, Drama")

            rec_res = self.client.get("/api/recommend/88888888")
            self.assertEqual(rec_res.status_code, 404)
            rec_err = rec_res.get_json()
            self.assertEqual(rec_err["error_code"], "NOT_IN_MODEL_YET")

    def test_sentiment_validation_and_warnings(self):
        # Invalid JSON
        r_bad = self.client.post("/api/sentiment", data="not json", content_type="application/json")
        self.assertEqual(r_bad.status_code, 400)

        # Non-string text
        r_int = self.client.post("/api/sentiment", json={"text": 12345})
        self.assertEqual(r_int.status_code, 400)
        self.assertEqual(r_int.get_json()["error_code"], "INVALID_TEXT_TYPE")

        # Too long (> 5000 chars)
        r_long = self.client.post("/api/sentiment", json={"text": "a" * 5001})
        self.assertEqual(r_long.status_code, 400)
        self.assertEqual(r_long.get_json()["error_code"], "TEXT_TOO_LONG")

        # Short text (< 10 words) triggers short_text_warning
        r_short = self.client.post("/api/sentiment", json={"text": "Not good at all, do not watch."})
        self.assertEqual(r_short.status_code, 200)
        body_short = r_short.get_json()
        self.assertEqual(body_short["predicted_sentiment"], "negative")
        self.assertIn("short_text_warning", body_short)

        # Normal >= 10 words review has no short_text_warning
        r_ok = self.client.post(
            "/api/sentiment",
            json={
                "review_text": (
                    "An absolute masterpiece with stunning visuals, incredible cinematography, "
                    "and brilliant acting from start to finish."
                )
            },
        )
        self.assertEqual(r_ok.status_code, 200)
        body_ok = r_ok.get_json()
        self.assertEqual(body_ok["predicted_sentiment"], "positive")
        self.assertNotIn("short_text_warning", body_ok)

    def test_global_json_404_and_405(self):
        r404 = self.client.get("/api/does-not-exist")
        self.assertEqual(r404.status_code, 404)
        self.assertEqual(r404.get_json()["error_code"], "NOT_FOUND")

        r405 = self.client.get("/api/sentiment")
        self.assertEqual(r405.status_code, 405)
        self.assertEqual(r405.get_json()["error_code"], "METHOD_NOT_ALLOWED")

    def test_log_sanitization_redacts_api_key(self):
        msg = "HTTPSConnectionPool: GET https://api.themoviedb.org/3/search/movie?query=test&api_key=SECRET12345 failed"
        clean = sanitize_log_message(msg)
        self.assertNotIn("SECRET12345", clean)
        self.assertIn("api_key=***", clean)


if __name__ == "__main__":
    unittest.main()
