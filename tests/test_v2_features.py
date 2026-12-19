"""
Tests for v2 Pha 3 (SQLite anonymous user store & personal hybrid recommender),
Pha 4 (model registry, rollback & thread-safe hot reload), and
Pha 5 (per-IP rate limit, FAST_PATH_ALLOW_WRITE=false, /privacy).
Uses isolated TemporaryDirectory for SQLite DB & model snapshots — zero writes to real data/ or models/.
"""

import os
import sys
import shutil
import tempfile
import unittest
from unittest.mock import patch

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for sub in ("src/serving", "src/models"):
    p = os.path.join(PROJECT_ROOT, sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import app as serving_app
from user_store import UserStore
from model_registry import register_current_models, rollback_to_version, load_registry


class TestV2UserPersonalAndOps(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.test_db = os.path.join(self.tmpdir.name, "test_users.db")
        self.orig_store = serving_app.user_store
        serving_app.user_store = UserStore(self.test_db)
        self.client = serving_app.app.test_client()
        with serving_app._rate_limit_lock:
            serving_app.fast_path_call_history.clear()
            serving_app.fast_path_calls_by_ip.clear()

    def tearDown(self):
        serving_app.user_store = self.orig_store
        self.tmpdir.cleanup()

    def test_privacy_page_served(self):
        res = self.client.get("/privacy")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Anonymous Cookie Identifier", res.get_data(as_text=True))

    def test_cold_start_and_personal_hybrid_and_self_delete(self):
        # Cold start (0 likes) -> cold_start_fallback
        r_cold = self.client.get("/api/recommend/personal?top_k=5")
        self.assertEqual(r_cold.status_code, 200)
        d_cold = r_cold.get_json()
        self.assertEqual(d_cold["strategy"], "cold_start_fallback")
        self.assertEqual(d_cold["recommendations_count"], 5)

        # Like The Dark Knight (155) and Inception (27205)
        self.assertEqual(self.client.post("/api/feedback", json={"movieId": 155, "action": "like"}).status_code, 200)
        self.assertEqual(self.client.post("/api/feedback", json={"movieId": 27205, "action": "like"}).status_code, 200)
        self.assertEqual(self.client.post("/api/watchlist", json={"movieId": 157336, "action": "add"}).status_code, 200)
        self.assertEqual(self.client.post("/api/impressions", json={"movieId": 49026, "source": "personal", "clicked": True}).status_code, 200)

        # Warm user -> hybrid_user_profile, excludes liked movies
        r_warm = self.client.get("/api/recommend/personal?top_k=5")
        self.assertEqual(r_warm.status_code, 200)
        d_warm = r_warm.get_json()
        self.assertEqual(d_warm["strategy"], "hybrid_user_profile")
        self.assertEqual(d_warm["liked_count"], 2)
        rec_ids = [x["movieId"] for x in d_warm["recommendations"]]
        self.assertNotIn(155, rec_ids)
        self.assertNotIn(27205, rec_ids)

        # Self-delete wipes all data
        r_del = self.client.delete("/api/user/me")
        self.assertEqual(r_del.status_code, 200)
        self.assertTrue(r_del.get_json()["deleted"])

        r_after = self.client.get("/api/user/state")
        self.assertEqual(r_after.get_json()["likes"], [])
        self.assertEqual(r_after.get_json()["watchlist"], [])

    def test_per_ip_rate_limit_isolation(self):
        # Exhaust IP A (10 calls)
        for _ in range(10):
            self.assertTrue(serving_app.check_fast_path_rate_limit("10.0.0.1"))
        self.assertFalse(serving_app.check_fast_path_rate_limit("10.0.0.1"))
        # IP B still has full quota
        self.assertTrue(serving_app.check_fast_path_rate_limit("10.0.0.2"))

    def test_fast_path_allow_write_false_disables_fast_path(self):
        with patch.dict(os.environ, {"FAST_PATH_ALLOW_WRITE": "false"}):
            h = self.client.get("/api/health").get_json()
            self.assertEqual(h["fast_path_ingest"]["status"], "DISABLED")
            self.assertFalse(h["fast_path_ingest"]["allow_write"])
            r = self.client.get("/api/search?q=zzz_nonexistent_public_mode_999")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_json()["source"], "cache_miss")

    def test_model_registry_register_and_rollback_in_sandbox(self):
        sb_models = os.path.join(self.tmpdir.name, "models")
        shutil.copytree(os.path.join(PROJECT_ROOT, "models"), sb_models)
        e1 = register_current_models(models_dir=sb_models, data_hash="hash_v1", version_id="v_test_1")
        e2 = register_current_models(models_dir=sb_models, data_hash="hash_v2", version_id="v_test_2")
        self.assertEqual(load_registry(sb_models)["active_version"], "v_test_2")
        reg = rollback_to_version("v_test_1", models_dir=sb_models)
        self.assertEqual(reg["active_version"], "v_test_1")
        self.assertEqual(e1["version_id"], "v_test_1")
        self.assertEqual(e2["version_id"], "v_test_2")

    def test_admin_hot_reload_auth_and_execution(self):
        # Disabled when ADMIN_API_TOKEN is empty
        with patch.dict(os.environ, {"ADMIN_API_TOKEN": ""}):
            self.assertEqual(self.client.post("/api/admin/reload").status_code, 403)
        # Wrong token rejected
        with patch.dict(os.environ, {"ADMIN_API_TOKEN": "topsecret"}):
            self.assertEqual(self.client.post("/api/admin/reload", headers={"X-Admin-Token": "wrong"}).status_code, 403)
            r_ok = self.client.post("/api/admin/reload", headers={"X-Admin-Token": "topsecret"})
            self.assertEqual(r_ok.status_code, 200)
            self.assertTrue(r_ok.get_json()["reloaded"])


if __name__ == "__main__":
    unittest.main()
