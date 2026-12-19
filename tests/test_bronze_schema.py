"""Unit tests for Tier 1 Bronze review rating handling and Tier 3 general unreliable-label filtering."""

import os
import sys
import subprocess
import tempfile
import unittest
import pandas as pd

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for sub in ("src/ingestion", "src/models"):
    p = os.path.join(PROJECT_ROOT, sub)
    if p not in sys.path:
        sys.path.insert(0, p)

from bronze_schema import build_bronze_rows
from train_sentiment import get_unreliable_mask


class TestBronzeReviewRatingHandling(unittest.TestCase):
    def _make_details(self, reviews_results):
        return {
            "id": 999999,
            "title": "Test Movie",
            "overview": "A valid overview for testing bronze schema.",
            "reviews": {"results": reviews_results},
        }

    def test_missing_or_empty_rating_leaves_rating_and_sentiment_empty(self):
        details = self._make_details([
            {
                "id": "rev_none",
                "content": "This is a sufficiently long review without any user rating provided.",
                "author_details": {"rating": None},
            },
            {
                "id": "rev_empty",
                "content": "Another sufficiently long review with an empty string rating value.",
                "author_details": {"rating": ""},
            },
            {
                "id": "rev_missing_key",
                "content": "A third sufficiently long review with missing author_details dict.",
            },
        ])
        rows = build_bronze_rows(details)["reviews"]
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(row["rating"], "")
            self.assertEqual(row["sentiment"], "")

    def test_numeric_ratings_map_to_expected_sentiment(self):
        details = self._make_details([
            {
                "id": "rev_pos",
                "content": "Absolutely brilliant cinematography and great performances throughout.",
                "author_details": {"rating": 8.0},
            },
            {
                "id": "rev_neg",
                "content": "Disappointing pacing and weak dialogue throughout the entire movie.",
                "author_details": {"rating": 4.0},
            },
        ])
        rows = build_bronze_rows(details)["reviews"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["rating"], "8.0")
        self.assertEqual(rows[0]["sentiment"], "positive")
        self.assertEqual(rows[1]["rating"], "4.0")
        self.assertEqual(rows[1]["sentiment"], "negative")

    def test_train_sentiment_general_rule_drops_unseen_7_and_nan(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            flags_path = os.path.join(tmpdir, "reviews_rating_flags.csv")
            pd.DataFrame([
                {"review_id": "confirmed_real_7", "rating_is_null": False, "tmdb_rating": 7.0},
                {"review_id": "confirmed_null_7", "rating_is_null": True, "tmdb_rating": ""},
            ]).to_csv(flags_path, index=False)
            df_sample = pd.DataFrame([
                {"review_id": "brand_new_unseen_7", "rating": 7.0, "sentiment_label": "positive"},
                {"review_id": "brand_new_nan", "rating": None, "sentiment_label": "unlabeled"},
                {"review_id": "confirmed_real_7", "rating": 7.0, "sentiment_label": "positive"},
                {"review_id": "brand_new_8", "rating": 8.0, "sentiment_label": "positive"},
                {"review_id": "brand_new_3", "rating": 3.0, "sentiment_label": "negative"},
            ])
            mask = get_unreliable_mask(df_sample, flags_path)
            self.assertEqual(mask.tolist(), [True, True, False, False, False])

    def test_e2e_sandbox_unrated_review_bronze_to_silver_to_sentiment_mask(self):
        """
        End-to-end sandbox check:
        Bronze (rating=None -> '') -> transform_silver.py -> Silver (rating=NaN, sentiment_label='unlabeled')
        -> train_sentiment.get_unreliable_mask() -> dropped (True).
        """
        details = {
            "id": 999999,
            "title": "Sandbox E2E Movie",
            "original_title": "Sandbox E2E Movie",
            "overview": "A complete overview for end-to-end sandbox testing of Bronze to Silver to Sentiment.",
            "release_date": "2024-05-01",
            "original_language": "en",
            "vote_average": 7.5,
            "vote_count": 250,
            "popularity": 42.0,
            "runtime": 115,
            "budget": 10000000,
            "revenue": 50000000,
            "poster_path": "/sandbox.jpg",
            "genres": [{"id": 18, "name": "Drama"}],
            "credits": {
                "cast": [{"name": "Actor One", "order": 0}],
                "crew": [{"name": "Director One", "job": "Director"}],
            },
            "keywords": {"keywords": [{"id": 1, "name": "sandbox"}]},
            "reviews": {
                "results": [
                    {
                        "id": "sandbox_rev_unrated",
                        "content": "This is a long enough review text from TMDb that has no user rating attached at all.",
                        "author_details": {"rating": None},
                    },
                    {
                        "id": "sandbox_rev_pos",
                        "content": "An incredible movie with great acting, solid pacing, and memorable visuals throughout.",
                        "author_details": {"rating": 8.0},
                    },
                    {
                        "id": "sandbox_rev_neg",
                        "content": "A very disappointing film with weak writing and poor character development overall.",
                        "author_details": {"rating": 3.0},
                    },
                ]
            },
        }
        bronze_rows = build_bronze_rows(details)

        with tempfile.TemporaryDirectory() as tmpdir:
            bronze_dir = os.path.join(tmpdir, "bronze")
            silver_dir = os.path.join(tmpdir, "silver")
            os.makedirs(bronze_dir, exist_ok=True)
            os.makedirs(silver_dir, exist_ok=True)

            for tbl in ("movies_metadata", "credits", "keywords", "reviews"):
                df_tbl = pd.DataFrame(bronze_rows[tbl])
                df_tbl.to_parquet(os.path.join(bronze_dir, f"{tbl}.parquet"), index=False)
                df_tbl.to_csv(os.path.join(bronze_dir, f"{tbl}.csv"), index=False)

            env = os.environ.copy()
            env["BRONZE_DIR"] = bronze_dir
            env["SILVER_DIR"] = silver_dir
            proc = subprocess.run(
                [sys.executable, os.path.join(PROJECT_ROOT, "src", "pipeline", "transform_silver.py")],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=f"transform_silver failed:\n{proc.stdout}\n{proc.stderr}")

            silver_rev_path = os.path.join(silver_dir, "silver_reviews.parquet")
            self.assertTrue(os.path.exists(silver_rev_path))
            df_silver = pd.read_parquet(silver_rev_path).set_index("review_id")

            # Verify unrated review becomes unlabeled with rating=NaN (NOT 7.0)
            self.assertEqual(df_silver.loc["sandbox_rev_unrated", "sentiment_label"], "unlabeled")
            self.assertTrue(pd.isna(df_silver.loc["sandbox_rev_unrated", "rating"]))
            self.assertFalse(bool(df_silver.loc["sandbox_rev_unrated", "has_user_rating"]))

            # Verify rated reviews retain numeric ratings & labels
            self.assertEqual(df_silver.loc["sandbox_rev_pos", "sentiment_label"], "positive")
            self.assertEqual(float(df_silver.loc["sandbox_rev_pos", "rating"]), 8.0)
            self.assertEqual(df_silver.loc["sandbox_rev_neg", "sentiment_label"], "negative")
            self.assertEqual(float(df_silver.loc["sandbox_rev_neg", "rating"]), 3.0)

            # Verify get_unreliable_mask drops sandbox_rev_unrated (both without and with flags file)
            df_silver_reset = df_silver.reset_index()
            flags_path = os.path.join(bronze_dir, "reviews_rating_flags.csv")
            mask_no_flags = get_unreliable_mask(df_silver_reset, flags_path)
            mask_by_id = dict(zip(df_silver_reset["review_id"], mask_no_flags.tolist()))
            self.assertTrue(mask_by_id["sandbox_rev_unrated"])
            self.assertFalse(mask_by_id["sandbox_rev_pos"])
            self.assertFalse(mask_by_id["sandbox_rev_neg"])

            # Also check with an empty flags file present
            pd.DataFrame(columns=["review_id", "rating_is_null", "tmdb_rating"]).to_csv(flags_path, index=False)
            mask_with_flags = get_unreliable_mask(df_silver_reset, flags_path)
            mask_by_id_2 = dict(zip(df_silver_reset["review_id"], mask_with_flags.tolist()))
            self.assertTrue(mask_by_id_2["sandbox_rev_unrated"])
            self.assertFalse(mask_by_id_2["sandbox_rev_pos"])
            self.assertFalse(mask_by_id_2["sandbox_rev_neg"])


if __name__ == "__main__":
    unittest.main()
