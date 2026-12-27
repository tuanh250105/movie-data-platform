"""
Unit & Integration Tests for Pha 1: DuckDB Silver ETL parity, Delta Lake ACID MERGE
(idempotency across repeated runs & restarts), and Delta Time Travel queries.
All tests run in isolated TemporaryDirectory sandboxes (zero writes to real data/).
"""

import os
import sys
import json
import tempfile
import unittest
import pandas as pd

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for sub in ("src/ingestion", "src/pipeline"):
    p = os.path.join(PROJECT_ROOT, sub)
    if p not in sys.path:
        sys.path.insert(0, p)

from bronze_schema import build_bronze_rows
from delta_bronze import merge_bronze_rows_to_delta, read_delta_version
from transform_silver_duckdb import transform_silver_duckdb


class TestDuckDBAndDeltaLake(unittest.TestCase):
    def _sample_movie(self, movie_id: int, title: str, rating=8.0):
        return build_bronze_rows({
            "id": movie_id,
            "title": title,
            "original_title": title,
            "overview": f"Overview for {title} with enough text for testing.",
            "release_date": "2024-05-01",
            "original_language": "en",
            "vote_average": 7.5,
            "vote_count": 200,
            "popularity": 25.0,
            "runtime": 110,
            "budget": 10000000,
            "revenue": 40000000,
            "poster_path": "/p.jpg",
            "genres": [{"id": 28, "name": "Action"}],
            "credits": {
                "cast": [{"name": "Lead Actor", "order": 0}],
                "crew": [{"name": "Main Director", "job": "Director"}],
            },
            "keywords": {"keywords": [{"id": 1, "name": "hero"}]},
            "reviews": {
                "results": [{
                    "id": f"rev_{movie_id}",
                    "content": "A very detailed review with more than twenty characters for testing.",
                    "author_details": {"rating": rating},
                }]
            },
        })

    def test_delta_merge_idempotent_and_time_travel(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            delta_root = os.path.join(tmpdir, "delta")
            m1 = self._sample_movie(1001, "Alpha Movie", rating=8.0)
            v0 = merge_bronze_rows_to_delta(delta_root, m1)
            self.assertEqual(v0["movies_metadata"], 0)

            # Upsert same movie again -> idempotent (still 1 row, no duplicate!)
            merge_bronze_rows_to_delta(delta_root, m1)
            df_after_dup = read_delta_version(os.path.join(delta_root, "movies_metadata"))
            self.assertEqual(len(df_after_dup), 1)

            # Upsert a second movie -> version increments, 2 rows total
            m2 = self._sample_movie(1002, "Beta Movie", rating=None)
            v_new = merge_bronze_rows_to_delta(delta_root, m2)
            self.assertGreater(v_new["movies_metadata"], 0)

            # Time travel: version 0 has 1 movie, latest version has 2 movies
            df_v0 = read_delta_version(os.path.join(delta_root, "movies_metadata"), version=0)
            df_latest = read_delta_version(os.path.join(delta_root, "movies_metadata"))
            self.assertEqual(len(df_v0), 1)
            self.assertEqual(len(df_latest), 2)
            self.assertEqual(set(df_latest["id"].astype(str)), {"1001", "1002"})

    def test_duckdb_silver_etl_handles_unrated_reviews_and_writes_delta(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            b_dir = os.path.join(tmpdir, "raw")
            s_dir = os.path.join(tmpdir, "silver")
            os.makedirs(b_dir, exist_ok=True)

            m1 = self._sample_movie(2001, "Movie Rated", rating=8.0)
            m2 = self._sample_movie(2002, "Movie Unrated", rating=None)
            for tbl in ("movies_metadata", "credits", "keywords", "reviews"):
                df = pd.DataFrame(m1[tbl] + m2[tbl])
                df.to_parquet(os.path.join(b_dir, f"{tbl}.parquet"), index=False)
                df.to_csv(os.path.join(b_dir, f"{tbl}.csv"), index=False)

            res = transform_silver_duckdb(bronze_dir=b_dir, silver_dir=s_dir, write_delta=True)
            self.assertEqual(res["silver_movies"], 2)
            self.assertEqual(res["silver_reviews"], 2)

            df_rev = pd.read_parquet(os.path.join(s_dir, "silver_reviews.parquet")).set_index("review_id")
            self.assertEqual(df_rev.loc["rev_2001", "sentiment_label"], "positive")
            self.assertEqual(df_rev.loc["rev_2002", "sentiment_label"], "unlabeled")
            self.assertTrue(pd.isna(df_rev.loc["rev_2002", "rating"]))
            self.assertTrue(os.path.exists(os.path.join(s_dir, "delta", "silver_movies", "_delta_log")))

    def test_cross_media_type_id_conflict_does_not_overwrite(self):
        """C2 guard: inserting a TV series with the same ID as an existing movie MUST NOT overwrite it."""
        with tempfile.TemporaryDirectory() as tmpdir:
            delta_root = os.path.join(tmpdir, "delta")
            conflict_log = os.path.join(tmpdir, "conflicts.jsonl")
            movie_rows = self._sample_movie(99999, "Original Movie Title", rating=8.5)
            merge_bronze_rows_to_delta(delta_root, movie_rows, conflict_log_path=conflict_log)

            tv_rows = build_bronze_rows({
                "id": 99999,
                "name": "Conflicting TV Series",
                "original_name": "Conflicting TV Series",
                "overview": "A TV series colliding with movie ID 99999.",
                "first_air_date": "2025-01-01",
                "original_language": "en",
                "vote_average": 9.0,
                "vote_count": 500,
                "popularity": 50.0,
                "genres": [{"id": 18, "name": "Drama"}],
                "credits": {"cast": [], "crew": []},
                "keywords": {"results": []},
                "reviews": {"results": []},
            }, media_type="tv")

            merge_bronze_rows_to_delta(delta_root, tv_rows, conflict_log_path=conflict_log)

            df_latest = read_delta_version(os.path.join(delta_root, "movies_metadata"))
            self.assertEqual(len(df_latest), 1)
            self.assertEqual(df_latest.iloc[0]["media_type"], "movie")
            self.assertEqual(df_latest.iloc[0]["title"], "Original Movie Title")
            self.assertTrue(os.path.isfile(conflict_log))
            with open(conflict_log, encoding="utf-8") as cf:
                recs = [json.loads(line) for line in cf if line.strip()]
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["id"], "99999")
            self.assertEqual(recs[0]["existing_media_type"], "movie")
            self.assertEqual(recs[0]["incoming_media_type"], "tv")

    def test_tmdb_crawler_cross_media_type_conflict_guard(self):
        """D5 guard: tmdb_crawler detects and logs cross-media_type id collisions without overwriting."""
        import tmdb_crawler

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, "movies_metadata.csv")
            conflict_log = os.path.join(tmpdir, "crawler_conflicts.jsonl")
            pd.DataFrame([{"id": 99999, "media_type": "movie", "title": "Original Movie"}]).to_csv(
                csv_path, index=False
            )
            mt_map = tmdb_crawler.load_existing_id_media_types(csv_path)
            self.assertEqual(mt_map, {99999: "movie"})

            self.assertFalse(
                tmdb_crawler.record_crawler_media_type_conflict(99999, mt_map[99999], "movie", conflict_log)
            )
            self.assertTrue(
                tmdb_crawler.record_crawler_media_type_conflict(99999, mt_map[99999], "tv", conflict_log)
            )
            with open(conflict_log, encoding="utf-8") as cf:
                recs = [json.loads(line) for line in cf if line.strip()]
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["source"], "tmdb_crawler")
            self.assertEqual(recs[0]["id"], 99999)
            self.assertEqual(recs[0]["existing_media_type"], "movie")
            self.assertEqual(recs[0]["incoming_media_type"], "tv")

    def test_on_demand_fast_path_cross_media_type_conflict_guard(self):
        """D5 guard: on_demand_ingest Fast-Path skips cross-media_type id collision without writing CSV."""
        from unittest.mock import patch
        import on_demand_ingest as odi

        with tempfile.TemporaryDirectory() as tmpdir:
            orig_raw = odi.RAW_DATA_DIR
            orig_ids = set(odi._known_ids)
            orig_mts = dict(odi._known_media_types)
            try:
                odi.RAW_DATA_DIR = tmpdir
                odi._known_ids = {"99999"}
                odi._known_media_types = {"99999": "tv"}

                fake_search = {"results": [{"id": 99999, "title": "Colliding Movie", "popularity": 10.0}]}
                fake_details = {
                    "id": 99999,
                    "title": "Colliding Movie",
                    "original_title": "Colliding Movie",
                    "overview": "A movie colliding with existing TV ID 99999.",
                    "release_date": "2025-01-01",
                    "original_language": "en",
                    "vote_average": 7.5,
                    "vote_count": 50,
                    "popularity": 10.0,
                    "genres": [{"id": 28, "name": "Action"}],
                    "credits": {"cast": [], "crew": []},
                    "keywords": {"keywords": []},
                    "reviews": {"results": []},
                }

                def _fake_get_tmdb(endpoint, **kwargs):
                    if endpoint == "/search/movie":
                        return fake_search
                    return fake_details

                with patch.object(odi, "get_tmdb", side_effect=_fake_get_tmdb):
                    res = odi.fetch_and_cache_movie_on_demand("Colliding Movie")
                self.assertIsNone(res)
                self.assertFalse(os.path.exists(os.path.join(tmpdir, "movies_metadata.csv")))
            finally:
                odi.RAW_DATA_DIR = orig_raw
                odi._known_ids = orig_ids
                odi._known_media_types = orig_mts

    def test_refresher_pandas_silver_cross_media_type_conflict_guard(self):
        """D5 guard: transform_silver.py (refresher --engine pandas path) preserves existing media_type & logs conflict."""
        import subprocess

        with tempfile.TemporaryDirectory() as tmpdir:
            b_dir = os.path.join(tmpdir, "raw")
            s_dir = os.path.join(tmpdir, "silver")
            os.makedirs(b_dir, exist_ok=True)
            os.makedirs(s_dir, exist_ok=True)
            conflict_log = os.path.join(tmpdir, "silver_pandas_conflicts.jsonl")

            movie_rows = self._sample_movie(99999, "Original Movie Title", rating=8.5)
            tv_rows = build_bronze_rows({
                "id": 99999,
                "name": "Conflicting TV Series",
                "original_name": "Conflicting TV Series",
                "overview": "A TV series colliding with movie ID 99999.",
                "first_air_date": "2025-01-01",
                "original_language": "en",
                "vote_average": 9.0,
                "vote_count": 500,
                "popularity": 50.0,
                "genres": [{"id": 18, "name": "Drama"}],
                "credits": {"cast": [], "crew": []},
                "keywords": {"results": []},
                "reviews": {"results": []},
            }, media_type="tv")

            for tbl in ("movies_metadata", "credits", "keywords", "reviews"):
                combined = movie_rows[tbl] + tv_rows[tbl]
                pd.DataFrame(combined).to_csv(os.path.join(b_dir, f"{tbl}.csv"), index=False)

            env = os.environ.copy()
            env["BRONZE_DIR"] = b_dir
            env["SILVER_DIR"] = s_dir
            env["MEDIA_TYPE_CONFLICTS_LOG"] = conflict_log
            proc = subprocess.run(
                [sys.executable, os.path.join(PROJECT_ROOT, "src", "pipeline", "transform_silver.py")],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            df_sm = pd.read_parquet(os.path.join(s_dir, "silver_movies.parquet"))
            self.assertEqual(len(df_sm), 1)
            self.assertEqual(df_sm.iloc[0]["media_type"], "movie")
            self.assertEqual(df_sm.iloc[0]["title"], "Original Movie Title")
            self.assertTrue(os.path.isfile(conflict_log))
            with open(conflict_log, encoding="utf-8") as cf:
                recs = [json.loads(line) for line in cf if line.strip()]
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["source"], "transform_silver_pandas")
            self.assertEqual(recs[0]["id"], 99999)
            self.assertEqual(recs[0]["existing_media_type"], "movie")
            self.assertEqual(recs[0]["incoming_media_type"], "tv")


if __name__ == "__main__":
    unittest.main()
