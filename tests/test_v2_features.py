"""
Comprehensive v2 Tests (Pha 3, 4, 5, 6, 8):
  - Anonymous SQLite user store, cookie flags (HttpOnly, SameSite, Secure), CSRF origin check,
    and verified cascade deletion across all 4 SQLite tables
  - Cold-start fallback & hybrid user-profile recommendations
  - Per-IP rate limiting + spoofed X-Forwarded-For rejection (TRUSTED_PROXY_COUNT=0)
  - FAST_PATH_ALLOW_WRITE=false write block (even when TMDB_API_KEY is present)
  - Model registry SLA rejection (< floors) + snapshot & atomic rollback
  - Admin hot-reload auth (disabled/wrong/valid Bearer & X-Admin-Token) + concurrent reload under load
  - refresh_pipeline.py sandbox failure gate (active models untouched, status=FAILED, exit!=0)
  - Backup & restore CLI (SQLite online backup + SHA-256 verification)

Uses isolated TemporaryDirectory for all DB/model/sandbox writes — zero writes to real data/ or models/.
"""

import json
import os
import sys
import shutil
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for sub in ("src/serving", "src/models", "src/pipeline", "tools"):
    p = os.path.join(PROJECT_ROOT, sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import app as serving_app
from user_store import UserStore
from model_registry import register_current_models, rollback_to_version, load_registry
import refresh_pipeline
from pipeline_lock import PipelineLockBusyError, acquire_pipeline_lock, default_lock_path
from backup_restore import create_backup, restore_backup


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
            serving_app.api_read_calls_by_ip.clear()
            serving_app.api_write_calls_by_ip.clear()
            serving_app.new_users_by_ip.clear()

    def tearDown(self):
        serving_app.user_store = self.orig_store
        self.tmpdir.cleanup()

    def test_privacy_page_served(self):
        res = self.client.get("/privacy")
        self.assertEqual(res.status_code, 200)
        body = res.get_data(as_text=True)
        self.assertIn('lang="vi"', body)
        self.assertIn('id="open-delete-modal"', body)
        self.assertIn("Quyền riêng tư", body)

    def test_importing_app_creates_no_files_in_data_dir(self):
        import subprocess
        # Import app in a fresh Python process pointing USER_DB_PATH to a non-existent temp path;
        # verify neither the temp DB nor data/user/users.db is created at import time.
        tmp_db = os.path.join(self.tmpdir.name, "should_not_exist.db")
        env = {**os.environ, "USER_DB_PATH": tmp_db}
        r = subprocess.run(
            [sys.executable, "-c", "import sys; sys.path.insert(0, 'src/serving'); import app; assert app.user_store is None"],
            cwd=PROJECT_ROOT, env=env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(tmp_db))
        self.assertFalse(os.path.exists(os.path.join(PROJECT_ROOT, "data", "user", "users.db")))

    def test_cookie_flags_and_csrf_protection(self):
        # Verify HttpOnly, SameSite=Lax, and Secure when FORCE_SECURE_COOKIE=true
        with patch.dict(os.environ, {"FORCE_SECURE_COOKIE": "true"}):
            r = self.client.post("/api/feedback", json={"movieId": 155, "action": "like"})
            self.assertEqual(r.status_code, 200)
            set_cookie = r.headers.get("Set-Cookie", "")
            self.assertIn("HttpOnly", set_cookie)
            self.assertIn("SameSite=Lax", set_cookie)
            self.assertIn("Secure", set_cookie)

        # Cross-origin POST/DELETE rejected by CSRF check
        r_csrf_post = self.client.post(
            "/api/feedback",
            json={"movieId": 27205, "action": "like"},
            headers={"Origin": "https://evil.example.com"},
        )
        self.assertEqual(r_csrf_post.status_code, 403)
        self.assertEqual(r_csrf_post.get_json()["error_code"], "CSRF_ORIGIN_MISMATCH")

        r_csrf_del = self.client.delete(
            "/api/user/me",
            headers={"Origin": "https://evil.example.com"},
        )
        self.assertEqual(r_csrf_del.status_code, 403)
        self.assertEqual(r_csrf_del.get_json()["error_code"], "CSRF_ORIGIN_MISMATCH")

        # Cross-origin Referer (when Origin is absent) is also rejected
        r_csrf_ref = self.client.post(
            "/api/watchlist",
            json={"movieId": 155, "action": "add"},
            headers={"Referer": "https://evil.example.com/attack.html"},
        )
        self.assertEqual(r_csrf_ref.status_code, 403)
        self.assertEqual(r_csrf_ref.get_json()["error_code"], "CSRF_ORIGIN_MISMATCH")

        # Origin: null (sandboxed iframe / data: URL / file://) MUST be rejected with 403
        r_csrf_null = self.client.post(
            "/api/feedback",
            json={"movieId": 155, "action": "like"},
            headers={"Origin": "null"},
        )
        self.assertEqual(r_csrf_null.status_code, 403)
        self.assertEqual(r_csrf_null.get_json()["error_code"], "CSRF_ORIGIN_MISMATCH")

        # Absent Origin AND Referer (non-browser CLI / curl) is intentionally allowed;
        # browser CSRF is blocked by SameSite=Lax cookie + Origin header on cross-site POST/DELETE.
        r_no_origin = self.client.post("/api/watchlist", json={"movieId": 155, "action": "add"})
        self.assertEqual(r_no_origin.status_code, 200)

    def test_cold_start_and_personal_hybrid_and_verified_cascade_delete(self):
        # Cold start (0 likes) -> cold_start_fallback
        r_cold = self.client.get("/api/recommend/personal?top_k=5")
        self.assertEqual(r_cold.status_code, 200)
        d_cold = r_cold.get_json()
        self.assertEqual(d_cold["strategy"], "cold_start_fallback")
        self.assertEqual(d_cold["recommendations_count"], 5)

        # Like, watchlist, impression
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

        # Self-delete wipes ALL 4 SQLite tables via ON DELETE CASCADE
        r_del = self.client.delete("/api/user/me")
        self.assertEqual(r_del.status_code, 200)
        self.assertTrue(r_del.get_json()["deleted"])

        conn = sqlite3.connect(self.test_db)
        try:
            for tbl in ("users", "feedback", "watchlist", "impressions"):
                cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                self.assertEqual(cnt, 0, f"Table {tbl} still has {cnt} rows after DELETE /api/user/me")
        finally:
            conn.close()

    def test_per_ip_rate_limit_isolation_and_spoofed_xff_ignored(self):
        # Exhaust IP A (10 calls)
        for _ in range(10):
            self.assertTrue(serving_app.check_fast_path_rate_limit("10.0.0.1"))
        self.assertFalse(serving_app.check_fast_path_rate_limit("10.0.0.1"))
        # IP B still has full quota
        self.assertTrue(serving_app.check_fast_path_rate_limit("10.0.0.2"))

        # With default TRUSTED_PROXY_COUNT=0, spoofed X-Forwarded-For must be ignored
        with serving_app.app.test_request_context(
            "/api/search?q=test",
            environ_base={"REMOTE_ADDR": "192.0.2.55"},
            headers={"X-Forwarded-For": "203.0.113.99"},
        ):
            self.assertEqual(serving_app._get_client_ip(), "192.0.2.55")

    def test_fast_path_allow_write_false_blocks_write_even_with_api_key(self):
        with patch.dict(os.environ, {"FAST_PATH_ALLOW_WRITE": "false", "TMDB_API_KEY": "DUMMY_TEST_KEY"}), \
             patch.object(serving_app, "fetch_and_cache_movie_on_demand") as mock_fetch:
            h = self.client.get("/api/health").get_json()
            self.assertEqual(h["fast_path_ingest"]["status"], "DISABLED")
            self.assertFalse(h["fast_path_ingest"]["allow_write"])
            r = self.client.get("/api/search?q=zzz_nonexistent_public_mode_999")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_json()["source"], "cache_miss")
            mock_fetch.assert_not_called()

    def test_model_registry_sla_rejection_and_rollback_in_sandbox(self):
        sb_models = os.path.join(self.tmpdir.name, "models")
        shutil.copytree(os.path.join(PROJECT_ROOT, "models"), sb_models)

        # 1. Valid registration & rollback
        e1 = register_current_models(models_dir=sb_models, data_hash="hash_v1", version_id="v_test_1")
        e2 = register_current_models(models_dir=sb_models, data_hash="hash_v2", version_id="v_test_2")
        self.assertEqual(load_registry(sb_models)["active_version"], "v_test_2")
        reg = rollback_to_version("v_test_1", models_dir=sb_models)
        self.assertEqual(reg["active_version"], "v_test_1")
        self.assertEqual(e1["version_id"], "v_test_1")
        self.assertEqual(e2["version_id"], "v_test_2")

        # 2. Below-SLA model MUST be rejected and active_version MUST remain v_test_1
        metrics_p = os.path.join(sb_models, "sentiment_metrics.json")
        with open(metrics_p, "r", encoding="utf-8") as f:
            bad_m = json.load(f)
        bad_m["clean_test"]["macro_f1"] = 0.50
        bad_m["clean_test"]["roc_auc"] = 0.60
        with open(metrics_p, "w", encoding="utf-8") as f:
            json.dump(bad_m, f)

        with self.assertRaises(ValueError):
            register_current_models(models_dir=sb_models, data_hash="hash_bad", version_id="v_bad")
        self.assertEqual(load_registry(sb_models)["active_version"], "v_test_1")

    def test_admin_hot_reload_auth_and_concurrent_requests(self):
        # Disabled when both ADMIN_RELOAD_TOKEN and ADMIN_API_TOKEN are empty
        with patch.dict(os.environ, {"ADMIN_RELOAD_TOKEN": "", "ADMIN_API_TOKEN": ""}):
            self.assertEqual(self.client.post("/api/admin/reload").status_code, 403)
        # Wrong token rejected; X-Admin-Token & Bearer accepted
        with patch.dict(os.environ, {"ADMIN_RELOAD_TOKEN": "topsecret", "ADMIN_API_TOKEN": ""}):
            self.assertEqual(self.client.post("/api/admin/reload", headers={"X-Admin-Token": "wrong"}).status_code, 403)
            r_ok = self.client.post("/api/admin/reload", headers={"Authorization": "Bearer topsecret"})
            self.assertEqual(r_ok.status_code, 200)
            self.assertTrue(r_ok.get_json()["reloaded"])

        # Concurrent requests during reload_models() must all succeed (0 errors)
        errors = []
        def worker():
            c = serving_app.app.test_client()
            for _ in range(5):
                resp = c.get("/api/recommend/155?top_k=5")
                if resp.status_code != 200:
                    errors.append(resp.status_code)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        serving_app.reload_models()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])

    def test_refresh_pipeline_sandbox_failure_preserves_active_models(self):
        sb = os.path.join(self.tmpdir.name, "refresh_sb")
        sb_models = os.path.join(sb, "models")
        shutil.copytree(os.path.join(PROJECT_ROOT, "models"), sb_models)
        orig_metrics_bytes = open(os.path.join(sb_models, "sentiment_metrics.json"), "rb").read()

        # Run refresh_pipeline against empty sandbox/raw -> must fail before promoting, exit(1), and keep active models intact
        os.makedirs(os.path.join(sb, "raw"), exist_ok=True)
        with self.assertRaises(SystemExit) as ctx:
            refresh_pipeline.run_refresh(engine="duckdb", crawl_target=0, sandbox_dir=sb)
        self.assertNotEqual(ctx.exception.code, 0)

        status_p = os.path.join(sb_models, "refresh_status.json")
        self.assertTrue(os.path.exists(status_p))
        st = json.load(open(status_p, encoding="utf-8"))
        self.assertEqual(st["status"], "FAILED")
        self.assertEqual(open(os.path.join(sb_models, "sentiment_metrics.json"), "rb").read(), orig_metrics_bytes)

    def test_backup_and_restore_roundtrip(self):
        store = UserStore(self.test_db)
        store.set_feedback("u-backup", 155, "like")
        out_dir = os.path.join(self.tmpdir.name, "backups")
        archive = create_backup(out_dir, self.test_db, os.path.join(PROJECT_ROOT, "models"))
        restore_dir = os.path.join(self.tmpdir.name, "restored")
        res = restore_backup(archive, restore_dir)
        self.assertEqual(res["verified_files"], 6)
        restored_store = UserStore(os.path.join(restore_dir, "users.db"))
        self.assertEqual(restored_store.get_user_state("u-backup")["likes"], [155])

    def test_pipeline_file_lock_blocks_overlap_and_fast_path_and_releases_on_error(self):
        sb = os.path.join(self.tmpdir.name, "lock_sb")
        sb_raw = os.path.join(sb, "raw")
        os.makedirs(sb_raw, exist_ok=True)
        lock_p = default_lock_path(sb_raw)

        # 1. While lock is held, overlapping refresh_pipeline exits with code 2 (busy)
        with acquire_pipeline_lock(lock_p, owner="test_holder"):
            with self.assertRaises(PipelineLockBusyError):
                with acquire_pipeline_lock(lock_p, owner="second_holder"):
                    pass
            with self.assertRaises(SystemExit) as ctx:
                refresh_pipeline.run_refresh(engine="duckdb", crawl_target=0, sandbox_dir=sb)
            self.assertEqual(ctx.exception.code, 2)

        # 2. Lock released cleanly even after an exception inside context
        with self.assertRaises(RuntimeError):
            with acquire_pipeline_lock(lock_p, owner="crash_holder"):
                raise RuntimeError("simulated crash")
        with acquire_pipeline_lock(lock_p, owner="recovered_holder"):
            pass

        # 3. Fast-Path returns maintenance_locked notice instead of partial write when lock is busy
        with patch.dict(os.environ, {"FAST_PATH_ALLOW_WRITE": "true", "TMDB_API_KEY": "DUMMY"}), \
             patch.object(serving_app, "is_bronze_mounted", return_value=True), \
             patch.object(serving_app, "fetch_and_cache_movie_on_demand", side_effect=PipelineLockBusyError("busy")):
            r = self.client.get("/api/search?q=zzz_locked_maintenance_999")
            self.assertEqual(r.status_code, 200)
            body = r.get_json()
            self.assertEqual(body["source"], "maintenance_locked")
            self.assertIn("maintenance", body["notice"].lower())

    def test_task_specific_weights_separated_and_movie_155_top10_unchanged(self):
        # (a) /api/recommend/155 MUST keep 0.90/0.08/0.02 and exact Phase 0 baseline top-10
        r155 = self.client.get("/api/recommend/155?top_k=10")
        self.assertEqual(r155.status_code, 200)
        d155 = r155.get_json()
        self.assertIn("0.90 Sim + 0.08 Rating + 0.02 Pop", d155["strategy"]["weights"])
        top10_ids = [m["movieId"] for m in d155["recommendations"]]
        self.assertEqual(top10_ids, [49026, 272, 268, 414906, 31598, 22803, 414, 475557, 148866, 51608])

        # (a2) M1/M2 Tone & Semantic checks: Interstellar (157336) & Inception (27205) free of animation in top-5,
        # and M2 dense hybrid places Interstellar (157336) #1 for Inception (27205)
        for probe_id in (157336, 27205):
            rp = self.client.get(f"/api/recommend/{probe_id}?top_k=5").get_json()
            if probe_id == 27205:
                self.assertEqual(rp["recommendations"][0]["movieId"], 157336)
            for rec in rp["recommendations"]:
                self.assertNotIn("animation", str(rec.get("genres", "")).lower())

        # (b) /api/recommend/personal uses 0.50/0.25/0.25 (TMDb Bayesian + log1p vote_count)
        self.assertEqual(self.client.post("/api/feedback", json={"movieId": 155, "action": "like"}).status_code, 200)
        r_pers = self.client.get("/api/recommend/personal?top_k=10")
        self.assertEqual(r_pers.status_code, 200)
        d_pers = r_pers.get_json()
        self.assertIn("0.50 Sim + 0.25 Bayesian Rating + 0.25 log1p(vote_count)", d_pers["weights"])
        pers_ids = [m["movieId"] for m in d_pers["recommendations"]]
        self.assertNotEqual(pers_ids, top10_ids)

        # (c) /api/health exposes data_age_seconds, last_refresh_success_at, last_refresh_status
        h = self.client.get("/api/health").get_json()
        self.assertIn("data_age_seconds", h)
        self.assertIn("last_refresh_success_at", h)
        self.assertIn("last_refresh_status", h)
        self.assertIn("0.50 Sim", h["models"]["recommender"]["personal_hybrid_strategy"])

    def test_global_per_ip_rate_limit_read_write_and_spoofed_xff(self):
        with patch.dict(os.environ, {"API_READ_RATE_LIMIT_PER_MIN": "3", "API_WRITE_RATE_LIMIT_PER_MIN": "2"}):
            # IP A hits read limit (3 OK, 4th -> 429 JSON)
            for _ in range(3):
                r = self.client.get("/api/search?q=batman", environ_base={"REMOTE_ADDR": "10.1.0.1"})
                self.assertEqual(r.status_code, 200)
            r_429 = self.client.get(
                "/api/search?q=batman",
                environ_base={"REMOTE_ADDR": "10.1.0.1"},
                headers={"X-Forwarded-For": "203.0.113.99"},  # spoofed XFF ignored
            )
            self.assertEqual(r_429.status_code, 429)
            self.assertEqual(r_429.get_json()["error_code"], "RATE_LIMIT_EXCEEDED")
            self.assertEqual(r_429.get_json()["scope"], "read")

            # IP B has independent read bucket -> 200
            r_b = self.client.get("/api/search?q=batman", environ_base={"REMOTE_ADDR": "10.1.0.2"})
            self.assertEqual(r_b.status_code, 200)

            # Write bucket is separate (2 OK, 3rd -> 429 write)
            for mid in (155, 27205):
                rw = self.client.post("/api/feedback", json={"movieId": mid, "action": "like"}, environ_base={"REMOTE_ADDR": "10.1.0.3"})
                self.assertEqual(rw.status_code, 200)
            rw_429 = self.client.post("/api/feedback", json={"movieId": 157336, "action": "like"}, environ_base={"REMOTE_ADDR": "10.1.0.3"})
            self.assertEqual(rw_429.status_code, 429)
            self.assertEqual(rw_429.get_json()["scope"], "write")

    def test_user_data_caps_catalog_check_new_user_ip_limit_and_retention_purge(self):
        # 1. Movie ID not in catalog rejected with 400
        r_bad = self.client.post("/api/feedback", json={"movieId": 999999999, "action": "like"})
        self.assertEqual(r_bad.status_code, 400)
        self.assertEqual(r_bad.get_json()["error_code"], "MOVIE_ID_NOT_IN_CATALOG")

        # 2. Per-user caps (feedback=2, watchlist=1, impressions=2)
        with patch.dict(os.environ, {"USER_MAX_FEEDBACK": "2", "USER_MAX_WATCHLIST": "1", "USER_MAX_IMPRESSIONS": "2"}):
            self.assertEqual(self.client.post("/api/feedback", json={"movieId": 155, "action": "like"}).status_code, 200)
            self.assertEqual(self.client.post("/api/feedback", json={"movieId": 27205, "action": "like"}).status_code, 200)
            r_fb_cap = self.client.post("/api/feedback", json={"movieId": 157336, "action": "like"})
            self.assertEqual(r_fb_cap.status_code, 400)
            self.assertEqual(r_fb_cap.get_json()["error_code"], "USER_QUOTA_EXCEEDED")

            self.assertEqual(self.client.post("/api/watchlist", json={"movieId": 155, "action": "add"}).status_code, 200)
            r_wl_cap = self.client.post("/api/watchlist", json={"movieId": 27205, "action": "add"})
            self.assertEqual(r_wl_cap.status_code, 400)
            self.assertEqual(r_wl_cap.get_json()["error_code"], "USER_QUOTA_EXCEEDED")

            self.assertEqual(self.client.post("/api/impressions", json={"movieId": 155, "source": "ui"}).status_code, 200)
            self.assertEqual(self.client.post("/api/impressions", json={"movieId": 27205, "source": "ui"}).status_code, 200)
            r_imp_cap = self.client.post("/api/impressions", json={"movieId": 157336, "source": "ui"})
            self.assertEqual(r_imp_cap.status_code, 400)
            self.assertEqual(r_imp_cap.get_json()["error_code"], "USER_QUOTA_EXCEEDED")

        # 3. New-user-per-IP-per-hour limit (2 new users allowed, 3rd -> 429)
        with patch.dict(os.environ, {"API_NEW_USERS_PER_IP_PER_HOUR": "2"}):
            for _ in range(2):
                c_new = serving_app.app.test_client()
                r_u = c_new.post("/api/feedback", json={"movieId": 155, "action": "like"}, environ_base={"REMOTE_ADDR": "10.2.0.1"})
                self.assertEqual(r_u.status_code, 200)
            c_3 = serving_app.app.test_client()
            r_u3 = c_3.post("/api/feedback", json={"movieId": 155, "action": "like"}, environ_base={"REMOTE_ADDR": "10.2.0.1"})
            self.assertEqual(r_u3.status_code, 429)
            self.assertEqual(r_u3.get_json()["error_code"], "NEW_USER_RATE_LIMIT_EXCEEDED")

        # 4. 365-day inactive user retention purge
        conn = sqlite3.connect(self.test_db)
        try:
            conn.execute("INSERT INTO users (user_id, created_at, last_seen_at) VALUES ('stale_u', '2020-01-01T00:00:00Z', '2020-01-01T00:00:00Z')")
            conn.execute("INSERT INTO feedback (user_id, movie_id, action, updated_at) VALUES ('stale_u', 155, 'like', '2020-01-01T00:00:00Z')")
            conn.commit()
        finally:
            conn.close()
        purged = serving_app.get_user_store().purge_inactive_users(retention_days=365)
        self.assertEqual(purged, 1)
        self.assertFalse(serving_app.get_user_store().user_exists("stale_u"))

    def test_validate_bronze_missing_dir_graceful_and_run_pipeline_lock(self):
        import subprocess
        missing_sb = os.path.join(self.tmpdir.name, "no_such_sb")
        r_vb = subprocess.run(
            [sys.executable, "src/ingestion/validate_bronze.py", "--sandbox-dir", missing_sb],
            cwd=PROJECT_ROOT, capture_output=True, text=True,
        )
        self.assertEqual(r_vb.returncode, 1)
        self.assertNotIn("Traceback", r_vb.stderr)
        self.assertIn("Bronze directory does not exist", r_vb.stdout)

        # run_pipeline.py exits code 2 when .pipeline.lock is held
        sb = os.path.join(self.tmpdir.name, "rp_lock_sb")
        os.makedirs(os.path.join(sb, "raw"), exist_ok=True)
        with acquire_pipeline_lock(default_lock_path(os.path.join(sb, "raw")), owner="test"):
            r_rp = subprocess.run(
                [sys.executable, "run_pipeline.py", "--sandbox-dir", sb, "--skip-train"],
                cwd=PROJECT_ROOT, capture_output=True, text=True,
            )
            self.assertEqual(r_rp.returncode, 2)
            self.assertIn("PIPELINE LOCK BUSY", r_rp.stderr)

    def test_media_type_filter_and_because_you_liked_explanation(self):
        # 1. Filter by media_type=tv returns only TV series
        r_tv = self.client.get("/api/search?q=game&media_type=tv&limit=10")
        self.assertEqual(r_tv.status_code, 200)
        d_tv = r_tv.get_json()
        self.assertGreater(d_tv["count"], 0)
        self.assertTrue(all(item["media_type"] == "tv" for item in d_tv["results"]))

        # 2. Filter by media_type=movie & genre=action returns only action movies
        r_mv = self.client.get("/api/search?q=batman&media_type=movie&genre=action&limit=10")
        self.assertEqual(r_mv.status_code, 200)
        d_mv = r_mv.get_json()
        self.assertGreater(d_mv["count"], 0)
        for item in d_mv["results"]:
            self.assertEqual(item["media_type"], "movie")
            self.assertIn("action", item["genres"].lower())

        # 3. /api/recommend/personal returns "because_you_liked" explanation when user has likes
        r_fb = self.client.post("/api/feedback", json={"movieId": 155, "action": "like"}, headers={"Origin": "http://localhost"})
        self.assertEqual(r_fb.status_code, 200)
        r_per = self.client.get("/api/recommend/personal?top_k=5")
        self.assertEqual(r_per.status_code, 200)
        d_per = r_per.get_json()
        self.assertEqual(d_per["strategy"], "hybrid_user_profile")
        self.assertGreater(len(d_per["recommendations"]), 0)
        for rec in d_per["recommendations"]:
            self.assertIn("media_type", rec)
            self.assertIn("because_you_liked", rec)
            self.assertEqual(rec["because_you_liked"]["movieId"], 155)
            self.assertEqual(rec["because_you_liked"]["title"], "The Dark Knight")


if __name__ == "__main__":
    unittest.main()
