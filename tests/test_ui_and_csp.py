import os
import re
import sys
import tempfile
import unittest

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SERVING_DIR = os.path.join(PROJECT_ROOT, "src", "serving")
STATIC_DIR = os.path.join(SERVING_DIR, "static")

if SERVING_DIR not in sys.path:
    sys.path.insert(0, SERVING_DIR)

import app as serving_app  # noqa: E402
from user_store import UserStore  # noqa: E402


class TestUIStaticCSPAndBatchMovies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        serving_app.app.config["TESTING"] = True
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.orig_store = serving_app.user_store
        serving_app.user_store = UserStore(os.path.join(cls.tmpdir.name, "users.db"))
        cls.client = serving_app.app.test_client()

    @classmethod
    def tearDownClass(cls):
        serving_app.user_store = cls.orig_store
        cls.tmpdir.cleanup()

    def test_static_routes_served(self):
        paths = [
            "/",
            "/privacy",
            "/favicon.ico",
            "/static/favicon.svg",
            "/static/css/app.css",
            "/static/js/i18n.js",
            "/static/js/api.js",
            "/static/js/app.js",
            "/static/js/privacy.js",
        ]
        for p in paths:
            resp = self.client.get(p)
            self.assertEqual(resp.status_code, 200, f"Expected 200 for {p}")
            resp.close()

    def test_csp_header_exact_match_between_flask_and_caddy_and_https_only_hsts(self):
        os.environ.pop("ENABLE_CSP_HEADER", None)
        r = self.client.get("/")
        flask_csp = r.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", flask_csp)
        self.assertIn("frame-ancestors 'none'", flask_csp)
        self.assertIn("img-src 'self' https://image.tmdb.org data:", flask_csp)
        self.assertNotIn("Strict-Transport-Security", r.headers)
        r.close()

        # Spoofed X-Forwarded-Proto on untrusted direct HTTP MUST NOT emit HSTS
        r_spoof = self.client.get("/", headers={"X-Forwarded-Proto": "https"})
        self.assertNotIn("Strict-Transport-Security", r_spoof.headers)
        r_spoof.close()

        # Genuine HTTPS request (request.is_secure == True) emits HSTS
        r_https = self.client.get("/", base_url="https://localhost")
        self.assertIn("Strict-Transport-Security", r_https.headers)
        r_https.close()

        # Caddyfile CSP must match Flask CSP verbatim
        with open(os.path.join(PROJECT_ROOT, "Caddyfile"), encoding="utf-8") as f:
            caddy = f.read()
        m = re.search(r'Content-Security-Policy\s+"([^"]+)"', caddy)
        self.assertIsNotNone(m, "CSP header not found in Caddyfile")
        self.assertEqual(m.group(1), flask_csp, "Caddyfile CSP and Flask CSP must match verbatim")
        self.assertIn("@https protocol https", caddy)
        self.assertRegex(caddy, r"header @https >?Strict-Transport-Security")

        # Env toggle disables Flask CSP
        os.environ["ENABLE_CSP_HEADER"] = "false"
        try:
            r_off = self.client.get("/")
            self.assertNotIn("Content-Security-Policy", r_off.headers)
            r_off.close()
        finally:
            os.environ.pop("ENABLE_CSP_HEADER", None)

    def test_health_reports_separate_app_and_model_versions(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(data.get("app_version"), serving_app.APP_VERSION)
        self.assertEqual(data.get("model_version"), serving_app.active_model_version)
        self.assertEqual(data.get("app_version"), os.getenv("APP_VERSION", "v2.0"))

    def test_html_no_inline_script_style_or_event_handlers_and_clean_copy(self):
        tmdb_line = "This product uses the TMDB API but is not endorsed or certified by TMDB."
        for fname in ("index.html", "privacy.html"):
            with open(os.path.join(STATIC_DIR, fname), encoding="utf-8") as f:
                html = f.read()
            self.assertIn(tmdb_line, html)
            for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I):
                attrs, body = m.group(1), m.group(2).strip()
                self.assertIn('src="/static/', attrs, f"Inline script found in {fname}")
                self.assertEqual(body, "", f"Non-empty script body in {fname}")
            self.assertNotRegex(html, r"<style\b", f"Inline <style> found in {fname}")
            self.assertNotRegex(html, r"\son[a-z]+\s*=", f"Inline event handler found in {fname}")
            self.assertNotRegex(html, r"\sstyle\s*=", f"Inline style= attribute found in {fname}")
            self.assertNotIn("Movie Lakehouse Serving Platform", html)
            self.assertNotIn("Anonymous Cookie Identifier", html)
            self.assertNotIn("Zero-PII", html)

    def test_js_no_unsafe_dom_or_hardcoded_metrics(self):
        js_dir = os.path.join(STATIC_DIR, "js")
        unsafe_re = re.compile(
            r"\binnerHTML\b|\bouterHTML\b|\binsertAdjacentHTML\b|document\.write\b|\beval\s*\(|new\s+Function\b|setAttribute\s*\(\s*['\"](on|style|href|src)"
        )
        for fname in os.listdir(js_dir):
            if not fname.endswith(".js"):
                continue
            with open(os.path.join(js_dir, fname), encoding="utf-8") as f:
                src = f.read()
            self.assertNotRegex(src, unsafe_re, f"Unsafe DOM/JS pattern in {fname}")
            self.assertNotIn("15.871", src, f"Hardcoded catalog size in {fname}")
            self.assertNotIn("85,39", src, f"Hardcoded accuracy in {fname}")
            self.assertNotIn("đa dạng hơn", src, f"Forbidden phrase in {fname}")
            self.assertNotIn("Trung binh", src, f"Missing diacritic typo in {fname}")

    def test_static_js_css_budget_under_100kb(self):
        total_bytes = 0
        for sub in ("css", "js"):
            d = os.path.join(STATIC_DIR, sub)
            for fname in os.listdir(d):
                total_bytes += os.path.getsize(os.path.join(d, fname))
        self.assertLessEqual(total_bytes, 100 * 1024, f"JS+CSS budget exceeded: {total_bytes} bytes")

    def test_batch_movies_endpoint_full_contract_no_cookie_and_rate_limited(self):
        # Valid with duplicates + unknown ID skipped; MUST NOT set any cookie
        r = self.client.get("/api/movies?ids=155,155,567973,999999999")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("Set-Cookie", r.headers)
        data = r.get_json()
        self.assertEqual(data["status"], "success")
        self.assertEqual([m["movieId"] for m in data["results"]], [155, 567973])
        self.assertTrue(all(m["recommendable"] is True for m in data["results"]))

        # Missing / empty
        for url in ("/api/movies", "/api/movies?ids=", "/api/movies?ids=,,,"):
            r_miss = self.client.get(url)
            self.assertEqual(r_miss.status_code, 400)
            self.assertEqual(r_miss.get_json()["error_code"], "MISSING_MOVIE_IDS")

        # Non-numeric / 0 / negative
        for bad in ("155,abc", "0", "-5", "155,-1"):
            r_bad = self.client.get(f"/api/movies?ids={bad}")
            self.assertEqual(r_bad.status_code, 400)
            self.assertEqual(r_bad.get_json()["error_code"], "INVALID_MOVIE_ID")

        # 51 unique IDs -> 400 TOO_MANY_IDS
        many = ",".join(str(i) for i in range(1, 52))
        r_many = self.client.get(f"/api/movies?ids={many}")
        self.assertEqual(r_many.status_code, 400)
        self.assertEqual(r_many.get_json()["error_code"], "TOO_MANY_IDS")

        # Counted toward global read rate limit
        with serving_app._rate_limit_lock:
            serving_app.api_read_calls_by_ip.clear()
        os.environ["API_READ_RATE_LIMIT_PER_MIN"] = "2"
        try:
            self.assertEqual(self.client.get("/api/movies?ids=155").status_code, 200)
            self.assertEqual(self.client.get("/api/movies?ids=155").status_code, 200)
            r_429 = self.client.get("/api/movies?ids=155")
            self.assertEqual(r_429.status_code, 429)
            self.assertEqual(r_429.get_json()["error_code"], "RATE_LIMIT_EXCEEDED")
        finally:
            os.environ.pop("API_READ_RATE_LIMIT_PER_MIN", None)
            with serving_app._rate_limit_lock:
                serving_app.api_read_calls_by_ip.clear()

    def test_cold_start_personal_uses_bayesian_rating_not_raw_low_vote_average(self):
        # Fresh client with 0 likes -> cold_start_fallback
        r = self.client.get("/api/recommend/personal?top_k=10")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(data["strategy"], "cold_start_fallback")
        recs = data["recommendations"]
        self.assertEqual(len(recs), 10)
        # No low-vote-count movie (e.g. < 500 votes) should dominate the top-10 cold start
        for rec in recs:
            self.assertGreaterEqual(rec["vote_count"], 500, f"Low vote_count movie in cold-start top-10: {rec}")

    def test_all_five_quick_chips_return_local_catalog_results(self):
        for term in ("Batman", "Inception", "Furie", "Parasite", "Interstellar"):
            r = self.client.get(f"/api/search?q={term}&limit=5")
            self.assertEqual(r.status_code, 200)
            data = r.get_json()
            self.assertEqual(data["source"], "local_catalog")
            self.assertGreaterEqual(data["count"], 1)

    def test_mit_license_file_exists(self):
        lic_path = os.path.join(PROJECT_ROOT, "LICENSE")
        self.assertTrue(os.path.isfile(lic_path))
        with open(lic_path, encoding="utf-8") as f:
            self.assertIn("MIT License", f.read())

    def test_remove_without_cookie_creates_no_user_row_but_valid_cookie_removes(self):
        """E1: action='remove' without cookie/existing user MUST NOT insert rows in users table."""
        import sqlite3

        db_path = serving_app.get_user_store().db_path
        # Repeated remove without cookie
        for _ in range(3):
            r1 = self.client.post("/api/feedback", json={"movieId": 155, "action": "remove"})
            self.assertEqual(r1.status_code, 200)
            self.assertNotIn("Set-Cookie", r1.headers)
            r2 = self.client.post("/api/watchlist", json={"movieId": 155, "action": "remove"})
            self.assertEqual(r2.status_code, 200)
            self.assertNotIn("Set-Cookie", r2.headers)

        if os.path.exists(db_path):
            conn = sqlite3.connect(db_path)
            try:
                cnt = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            finally:
                conn.close()
            self.assertEqual(cnt, 0)

        # Valid user with cookie can like/add and then remove cleanly
        self.assertEqual(self.client.post("/api/feedback", json={"movieId": 155, "action": "like"}).status_code, 200)
        self.assertEqual(self.client.post("/api/watchlist", json={"movieId": 155, "action": "add"}).status_code, 200)
        r_rm_fb = self.client.post("/api/feedback", json={"movieId": 155, "action": "remove"})
        self.assertEqual(r_rm_fb.status_code, 200)
        self.assertEqual(r_rm_fb.get_json()["likes"], [])
        r_rm_wl = self.client.post("/api/watchlist", json={"movieId": 155, "action": "remove"})
        self.assertEqual(r_rm_wl.status_code, 200)
        self.assertEqual(r_rm_wl.get_json()["watchlist"], [])

    def test_admin_reload_non_ascii_token_returns_403_not_500(self):
        """E3: hmac.compare_digest must encode to UTF-8 bytes so non-ASCII token returns 403."""
        orig = os.environ.get("ADMIN_RELOAD_TOKEN")
        os.environ["ADMIN_RELOAD_TOKEN"] = "secret-ascii-token"
        try:
            r = self.client.post("/api/admin/reload", headers={"X-Admin-Token": "không-phải-ascii-✓"})
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.get_json()["error_code"], "UNAUTHORIZED")
        finally:
            if orig is None:
                os.environ.pop("ADMIN_RELOAD_TOKEN", None)
            else:
                os.environ["ADMIN_RELOAD_TOKEN"] = orig

    def test_x_frame_options_deny_in_flask_and_caddyfile(self):
        """E4: X-Frame-Options must be DENY in both Flask and Caddyfile."""
        r = self.client.get("/")
        self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
        with open(os.path.join(PROJECT_ROOT, "Caddyfile"), encoding="utf-8") as f:
            caddy_txt = f.read()
        self.assertIn('X-Frame-Options "DENY"', caddy_txt)
        self.assertNotIn('X-Frame-Options "SAMEORIGIN"', caddy_txt)

    def test_rate_limit_inactive_ip_cleanup(self):
        """E9: IPs inactive > 10 minutes are pruned under _rate_limit_lock while active IPs remain."""
        import time as _time

        now = _time.time()
        with serving_app._rate_limit_lock:
            serving_app.api_read_calls_by_ip["10.0.0.1"] = [now - 700.0]
            serving_app.api_read_calls_by_ip["10.0.0.2"] = [now - 10.0]
            serving_app.api_write_calls_by_ip["10.0.0.3"] = [now - 650.0]
            removed = serving_app._prune_inactive_rate_limit_ips(now, force=True)
            self.assertGreaterEqual(removed, 2)
            self.assertNotIn("10.0.0.1", serving_app.api_read_calls_by_ip)
            self.assertIn("10.0.0.2", serving_app.api_read_calls_by_ip)
            self.assertNotIn("10.0.0.3", serving_app.api_write_calls_by_ip)
            serving_app.api_read_calls_by_ip.pop("10.0.0.2", None)


if __name__ == "__main__":
    unittest.main()
