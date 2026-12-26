import os
import re
import sys
import unittest

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SERVING_DIR = os.path.join(PROJECT_ROOT, "src", "serving")
STATIC_DIR = os.path.join(SERVING_DIR, "static")

if SERVING_DIR not in sys.path:
    sys.path.insert(0, SERVING_DIR)

import app as serving_app  # noqa: E402


class TestUIStaticCSPAndBatchMovies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        serving_app.app.config["TESTING"] = True
        cls.client = serving_app.app.test_client()

    def test_static_routes_served(self):
        paths = [
            "/",
            "/privacy",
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

    def test_csp_header_default_and_env_toggle_and_https_only_hsts(self):
        # Default enabled
        os.environ.pop("ENABLE_CSP_HEADER", None)
        r = self.client.get("/")
        csp = r.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertIn("style-src 'self'", csp)
        self.assertIn("img-src 'self' https://image.tmdb.org data:", csp)
        self.assertNotIn("Strict-Transport-Security", r.headers)
        r.close()

        # HTTPS forwarded -> HSTS present
        r_https = self.client.get("/", headers={"X-Forwarded-Proto": "https"})
        self.assertIn("Strict-Transport-Security", r_https.headers)
        r_https.close()

        # Disabled via env
        os.environ["ENABLE_CSP_HEADER"] = "false"
        try:
            r_off = self.client.get("/")
            self.assertNotIn("Content-Security-Policy", r_off.headers)
            r_off.close()
        finally:
            os.environ.pop("ENABLE_CSP_HEADER", None)

    def test_caddyfile_has_strict_csp_and_https_only_hsts(self):
        caddy = open(os.path.join(PROJECT_ROOT, "Caddyfile"), encoding="utf-8").read()
        self.assertIn("Content-Security-Policy", caddy)
        self.assertIn("img-src 'self' https://image.tmdb.org data:", caddy)
        self.assertIn("@https protocol https", caddy)
        self.assertIn("header @https Strict-Transport-Security", caddy)

    def test_html_no_inline_script_style_or_event_handlers_and_attribution(self):
        tmdb_line = "This product uses the TMDB API but is not endorsed or certified by TMDB."
        for fname in ("index.html", "privacy.html"):
            html = open(os.path.join(STATIC_DIR, fname), encoding="utf-8").read()
            self.assertIn(tmdb_line, html)
            # Only <script src="/static/..."> allowed; no inline script body
            for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I):
                attrs, body = m.group(1), m.group(2).strip()
                self.assertIn('src="/static/', attrs, f"Inline script found in {fname}")
                self.assertEqual(body, "", f"Non-empty script body in {fname}")
            self.assertNotRegex(html, r"<style\b", f"Inline <style> found in {fname}")
            self.assertNotRegex(html, r"\son[a-z]+\s*=", f"Inline event handler found in {fname}")
            self.assertNotRegex(html, r"\sstyle\s*=", f"Inline style= attribute found in {fname}")

        privacy_html = open(os.path.join(STATIC_DIR, "privacy.html"), encoding="utf-8").read()
        self.assertNotIn("Zero-PII", privacy_html)

    def test_js_no_innerhtml_or_eval_and_no_hardcoded_metrics(self):
        js_dir = os.path.join(STATIC_DIR, "js")
        for fname in os.listdir(js_dir):
            if not fname.endswith(".js"):
                continue
            src = open(os.path.join(js_dir, fname), encoding="utf-8").read()
            self.assertNotRegex(src, r"\binnerHTML\b|\bouterHTML\b|\binsertAdjacentHTML\b|\beval\s*\(|new\s+Function\b", f"Unsafe DOM/JS in {fname}")
            self.assertNotIn("15.871", src, f"Hardcoded catalog size in {fname}")
            self.assertNotIn("85,39", src, f"Hardcoded accuracy in {fname}")
            self.assertNotIn("đa dạng hơn", src, f"Forbidden phrase in {fname}")

    def test_static_js_css_budget_under_100kb(self):
        total_bytes = 0
        for sub in ("css", "js"):
            d = os.path.join(STATIC_DIR, sub)
            for fname in os.listdir(d):
                total_bytes += os.path.getsize(os.path.join(d, fname))
        self.assertLessEqual(total_bytes, 100 * 1024, f"JS+CSS budget exceeded: {total_bytes} bytes")

    def test_batch_movies_endpoint(self):
        # Valid with duplicates + unknown ID skipped
        r = self.client.get("/api/movies?ids=155,155,567973,999999999")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(data["status"], "success")
        ids = [m["movieId"] for m in data["results"]]
        self.assertEqual(ids, [155, 567973])
        self.assertTrue(all(m["recommendable"] is True for m in data["results"]))

        # Missing ids
        r_miss = self.client.get("/api/movies")
        self.assertEqual(r_miss.status_code, 400)
        self.assertEqual(r_miss.get_json()["error_code"], "MISSING_MOVIE_IDS")

        # Invalid id
        r_bad = self.client.get("/api/movies?ids=155,abc")
        self.assertEqual(r_bad.status_code, 400)
        self.assertEqual(r_bad.get_json()["error_code"], "INVALID_MOVIE_ID")

        # Too many (> 50)
        many = ",".join(str(i) for i in range(1, 52))
        r_many = self.client.get(f"/api/movies?ids={many}")
        self.assertEqual(r_many.status_code, 400)
        self.assertEqual(r_many.get_json()["error_code"], "TOO_MANY_IDS")

    def test_all_five_quick_chips_return_local_catalog_results(self):
        chips = ["Batman", "Inception", "Furie", "Parasite", "Interstellar"]
        for term in chips:
            r = self.client.get(f"/api/search?q={term}&limit=5")
            self.assertEqual(r.status_code, 200)
            data = r.get_json()
            self.assertEqual(data["source"], "local_catalog", f"Chip '{term}' did not hit local catalog")
            self.assertGreaterEqual(data["count"], 1, f"Chip '{term}' returned 0 results")


if __name__ == "__main__":
    unittest.main()
