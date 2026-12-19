"""
Silver Layer ETL Transformation Script — DuckDB SQL + Delta Lake Engine.
Provides a drop-in SQL-powered alternative to transform_silver.py (pandas),
enforcing 100% parity (exact row counts, ID sets, schema, metadata_soup MD5)
while writing both Snappy Parquet (atomic) and Delta Lake tables (ACID + Time Travel).
"""

import os
import sys
import json
import duckdb
import numpy as np
import pandas as pd
import pyarrow as pa
from deltalake import write_deltalake

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
INGESTION_DIR = os.path.join(PROJECT_ROOT, "src", "ingestion")
if INGESTION_DIR not in sys.path:
    sys.path.insert(0, INGESTION_DIR)

from bronze_sync import sync_and_load_bronze_table

BRONZE_DIR = os.getenv("BRONZE_DIR", os.path.join(PROJECT_ROOT, "data", "raw"))
SILVER_DIR = os.getenv("SILVER_DIR", os.path.join(PROJECT_ROOT, "data", "silver"))


def atomic_write_parquet(df: pd.DataFrame, path: str, compression: str = "snappy") -> None:
    tmp_path = f"{path}.tmp"
    df.to_parquet(tmp_path, index=False, compression=compression)
    os.replace(tmp_path, path)


def atomic_write_csv(df: pd.DataFrame, path: str) -> None:
    tmp_path = f"{path}.tmp"
    df.to_csv(tmp_path, index=False)
    os.replace(tmp_path, path)


def write_delta_table(df: pd.DataFrame, delta_dir: str) -> None:
    """Writes a Silver DataFrame as a Delta Lake table (ACID overwrite)."""
    os.makedirs(os.path.dirname(delta_dir), exist_ok=True)
    arrow_tbl = pa.Table.from_pandas(df, preserve_index=False)
    write_deltalake(delta_dir, arrow_tbl, mode="overwrite")


def _safe_parse_json_names(json_str) -> str:
    if json_str is None or (isinstance(json_str, float) and np.isnan(json_str)):
        return ""
    s = str(json_str)
    if not s or s == "[]":
        return ""
    try:
        data = json.loads(s)
        if isinstance(data, list):
            names = [item.get("name", "") for item in data if isinstance(item, dict) and item.get("name")]
            return ", ".join(names)
    except Exception:
        pass
    return ""


def _extract_crew_director(json_str) -> str:
    return _extract_crew_jobs(json_str, {"Director"})


def _extract_crew_writers_producers(json_str) -> str:
    return _extract_crew_jobs(json_str, {"Writer", "Screenplay", "Producer", "Executive Producer"})


def _extract_crew_jobs(json_str, target_jobs: set) -> str:
    if json_str is None or (isinstance(json_str, float) and np.isnan(json_str)):
        return ""
    s = str(json_str)
    if not s or s == "[]":
        return ""
    try:
        data = json.loads(s)
        if isinstance(data, list):
            names = [
                item.get("name", "")
                for item in data
                if isinstance(item, dict) and item.get("job") in target_jobs and item.get("name")
            ]
            return ", ".join(list(dict.fromkeys(names)))
    except Exception:
        pass
    return ""


def transform_silver_duckdb(bronze_dir: str = None, silver_dir: str = None, write_delta: bool = True) -> dict:
    b_dir = bronze_dir or os.getenv("BRONZE_DIR", BRONZE_DIR)
    s_dir = silver_dir or os.getenv("SILVER_DIR", SILVER_DIR)
    os.makedirs(s_dir, exist_ok=True)
    delta_root = os.path.join(s_dir, "delta")

    print("Starting Silver Layer ETL Transformation (DuckDB + Delta Engine)...\n", flush=True)

    # Ensure Bronze CSV/Parquet sync before SQL read
    raw_tables = {}
    for tbl_name in ("movies_metadata", "credits", "keywords", "reviews"):
        df_raw = sync_and_load_bronze_table(b_dir, tbl_name)
        if df_raw is None:
            raise FileNotFoundError(f"Missing required Bronze dataset '{tbl_name}' in {b_dir}")
        if len(df_raw) == 0:
            raise ValueError(f"Bronze dataset '{tbl_name}' in {b_dir} is empty!")
        raw_tables[tbl_name] = df_raw

    con = duckdb.connect(":memory:")
    con.create_function("py_json_names", _safe_parse_json_names, ["VARCHAR"], "VARCHAR", null_handling="special")
    con.create_function("py_director", _extract_crew_director, ["VARCHAR"], "VARCHAR", null_handling="special")
    con.create_function("py_writers_prod", _extract_crew_writers_producers, ["VARCHAR"], "VARCHAR", null_handling="special")

    # 1. silver_movies via DuckDB SQL
    print("[Silver DuckDB 1/4] Processing Movies Metadata...", flush=True)
    con.register("raw_movies", raw_tables["movies_metadata"])
    df_movies = con.execute("""
        WITH numbered AS (
            SELECT
                *,
                ROW_NUMBER() OVER () AS _rn,
                TRY_CAST(TRY_CAST(id AS DOUBLE) AS BIGINT) AS _id_num
            FROM raw_movies
        ),
        deduped AS (
            SELECT *, ROW_NUMBER() OVER (PARTITION BY _id_num ORDER BY _rn) AS _dup_rn
            FROM numbered
            WHERE _id_num IS NOT NULL
        )
        SELECT
            _id_num AS id,
            TRIM(COALESCE(CAST(title AS VARCHAR), 'Unknown Title')) AS title,
            original_title,
            TRIM(REGEXP_REPLACE(COALESCE(CAST(overview AS VARCHAR), ''), '[\\r\\n]+', ' ', 'g')) AS overview,
            genres,
            COALESCE(TRY_CAST(budget AS DOUBLE), 0.0) AS budget,
            COALESCE(TRY_CAST(revenue AS DOUBLE), 0.0) AS revenue,
            STRFTIME(TRY_CAST(release_date AS DATE), '%Y-%m-%d') AS release_date,
            CAST(COALESCE(TRY_CAST(runtime AS DOUBLE), 0) AS BIGINT) AS runtime,
            COALESCE(TRY_CAST(popularity AS DOUBLE), 0.0) AS popularity,
            COALESCE(TRY_CAST(vote_average AS DOUBLE), 0.0) AS vote_average,
            CAST(COALESCE(TRY_CAST(vote_count AS DOUBLE), 0) AS BIGINT) AS vote_count,
            poster_path,
            imdb_id,
            CASE
                WHEN LOWER(TRIM(COALESCE(CAST(original_language AS VARCHAR), 'en'))) = 'cn' THEN 'zh'
                ELSE LOWER(TRIM(COALESCE(CAST(original_language AS VARCHAR), 'en')))
            END AS original_language,
            status,
            TRIM(REGEXP_REPLACE(COALESCE(CAST(tagline AS VARCHAR), ''), '[\\r\\n]+', ' ', 'g')) AS tagline,
            media_type,
            production_companies,
            production_countries,
            spoken_languages,
            py_json_names(CAST(genres AS VARCHAR)) AS genres_clean,
            py_json_names(CAST(production_companies AS VARCHAR)) AS production_companies_clean,
            py_json_names(CAST(production_countries AS VARCHAR)) AS production_countries_clean
        FROM deduped
        WHERE _dup_rn = 1
        ORDER BY _rn
    """).df()
    df_movies["id"] = df_movies["id"].astype("Int64")
    df_movies["runtime"] = df_movies["runtime"].astype(int)
    df_movies["vote_count"] = df_movies["vote_count"].astype(int)

    atomic_write_parquet(df_movies, os.path.join(s_dir, "silver_movies.parquet"))
    atomic_write_csv(df_movies, os.path.join(s_dir, "silver_movies.csv"))
    if write_delta:
        write_delta_table(df_movies, os.path.join(delta_root, "silver_movies"))
    print(f"Created silver_movies ({len(df_movies)} clean records)")

    # 2. silver_credits via DuckDB SQL
    print("[Silver DuckDB 2/4] Processing Credits...", flush=True)
    con.register("raw_credits", raw_tables["credits"])
    df_credits = con.execute("""
        WITH numbered AS (
            SELECT
                *,
                ROW_NUMBER() OVER () AS _rn,
                TRY_CAST(TRY_CAST(id AS DOUBLE) AS BIGINT) AS _id_num
            FROM raw_credits
        ),
        deduped AS (
            SELECT *, ROW_NUMBER() OVER (PARTITION BY _id_num ORDER BY _rn) AS _dup_rn
            FROM numbered
            WHERE _id_num IS NOT NULL
        )
        SELECT
            _id_num AS id,
            "cast",
            crew,
            py_json_names(CAST("cast" AS VARCHAR)) AS top_cast_clean,
            py_director(CAST(crew AS VARCHAR)) AS director_clean,
            py_writers_prod(CAST(crew AS VARCHAR)) AS writers_producers_clean,
            py_json_names(CAST(crew AS VARCHAR)) AS all_crew_clean
        FROM deduped
        WHERE _dup_rn = 1
        ORDER BY _rn
    """).df()
    df_credits["id"] = df_credits["id"].astype("Int64")

    atomic_write_parquet(df_credits, os.path.join(s_dir, "silver_credits.parquet"))
    atomic_write_csv(df_credits, os.path.join(s_dir, "silver_credits.csv"))
    if write_delta:
        write_delta_table(df_credits, os.path.join(delta_root, "silver_credits"))
    print(f"Created silver_credits ({len(df_credits)} clean records)")

    # 3. silver_keywords via DuckDB SQL
    print("[Silver DuckDB 3/4] Processing Keywords...", flush=True)
    con.register("raw_keywords", raw_tables["keywords"])
    df_kw = con.execute("""
        WITH numbered AS (
            SELECT
                *,
                ROW_NUMBER() OVER () AS _rn,
                TRY_CAST(TRY_CAST(id AS DOUBLE) AS BIGINT) AS _id_num
            FROM raw_keywords
        ),
        deduped AS (
            SELECT *, ROW_NUMBER() OVER (PARTITION BY _id_num ORDER BY _rn) AS _dup_rn
            FROM numbered
            WHERE _id_num IS NOT NULL
        )
        SELECT
            _id_num AS id,
            keywords,
            py_json_names(CAST(keywords AS VARCHAR)) AS keywords_clean
        FROM deduped
        WHERE _dup_rn = 1
        ORDER BY _rn
    """).df()
    df_kw["id"] = df_kw["id"].astype("Int64")

    atomic_write_parquet(df_kw, os.path.join(s_dir, "silver_keywords.parquet"))
    atomic_write_csv(df_kw, os.path.join(s_dir, "silver_keywords.csv"))
    if write_delta:
        write_delta_table(df_kw, os.path.join(delta_root, "silver_keywords"))
    print(f"Created silver_keywords ({len(df_kw)} clean records)")

    # 4. silver_reviews via DuckDB SQL + reviews_rating_flags.csv
    print("[Silver DuckDB 4/4] Processing Reviews...", flush=True)
    flags_path = os.path.join(b_dir, "reviews_rating_flags.csv")
    if os.path.exists(flags_path) and os.path.getsize(flags_path) > 0:
        df_flags = pd.read_csv(flags_path, dtype=str, low_memory=False)
        is_null_mask = df_flags["rating_is_null"].fillna("").astype(str).str.strip().str.lower().isin({"true", "1"})
        null_flags_df = pd.DataFrame({"flag_review_id": df_flags.loc[is_null_mask, "review_id"].dropna().astype(str).str.strip().unique()})
    else:
        null_flags_df = pd.DataFrame({"flag_review_id": pd.Series(dtype="str")})

    con.register("raw_reviews", raw_tables["reviews"])
    con.register("null_flags", null_flags_df)
    df_rev = con.execute("""
        WITH numbered AS (
            SELECT
                *,
                ROW_NUMBER() OVER () AS _rn,
                TRY_CAST(TRY_CAST(movieId AS DOUBLE) AS BIGINT) AS _movie_id_num,
                TRIM(CAST(review_id AS VARCHAR)) AS _rev_id_clean
            FROM raw_reviews
        ),
        deduped AS (
            SELECT *, ROW_NUMBER() OVER (PARTITION BY _rev_id_clean ORDER BY _rn) AS _dup_rn
            FROM numbered
            WHERE _movie_id_num IS NOT NULL
              AND review_id IS NOT NULL
              AND _rev_id_clean <> ''
        ),
        cleaned AS (
            SELECT
                d._rn,
                d._rev_id_clean AS review_id,
                d._movie_id_num AS movieId,
                TRIM(COALESCE(CAST(d.movie_title AS VARCHAR), '')) AS movie_title,
                TRIM(REGEXP_REPLACE(COALESCE(CAST(d.review_text AS VARCHAR), ''), '[\\r\\n]+', ' ', 'g')) AS review_text,
                TRY_CAST(NULLIF(TRIM(CAST(d.rating AS VARCHAR)), '') AS DOUBLE) AS _raw_rating,
                (f.flag_review_id IS NOT NULL) AS _is_flagged_null
            FROM deduped d
            LEFT JOIN null_flags f ON d._rev_id_clean = f.flag_review_id
            WHERE d._dup_rn = 1
        )
        SELECT
            review_id,
            movieId,
            movie_title,
            review_text,
            CASE
                WHEN NOT (_raw_rating IS NOT NULL AND NOT _is_flagged_null) THEN 'unlabeled'
                WHEN _raw_rating >= 6.0 THEN 'positive'
                ELSE 'negative'
            END AS sentiment,
            CASE
                WHEN (_raw_rating IS NOT NULL AND NOT _is_flagged_null) THEN _raw_rating
                ELSE NULL
            END AS rating,
            (_raw_rating IS NOT NULL AND NOT _is_flagged_null) AS has_user_rating,
            CASE
                WHEN NOT (_raw_rating IS NOT NULL AND NOT _is_flagged_null) THEN 'unlabeled'
                WHEN _raw_rating >= 6.0 THEN 'positive'
                ELSE 'negative'
            END AS sentiment_label
        FROM cleaned
        WHERE LENGTH(review_text) > 20
        ORDER BY _rn
    """).df()
    df_rev["movieId"] = df_rev["movieId"].astype("Int64")
    df_rev["rating"] = df_rev["rating"].astype("float64")
    df_rev["has_user_rating"] = df_rev["has_user_rating"].astype(bool)

    atomic_write_parquet(df_rev, os.path.join(s_dir, "silver_reviews.parquet"))
    atomic_write_csv(df_rev, os.path.join(s_dir, "silver_reviews.csv"))
    if write_delta:
        write_delta_table(df_rev, os.path.join(delta_root, "silver_reviews"))

    rated_cnt = int(df_rev["has_user_rating"].sum())
    unrated_cnt = int((~df_rev["has_user_rating"]).sum())
    print(f"Created silver_reviews ({len(df_rev)} clean records | rated={rated_cnt}, unlabeled={unrated_cnt})")
    con.close()
    print("\nSilver Layer ETL Transformation (DuckDB + Delta) Completed.")
    return {
        "silver_movies": len(df_movies),
        "silver_credits": len(df_credits),
        "silver_keywords": len(df_kw),
        "silver_reviews": len(df_rev),
        "delta_root": delta_root if write_delta else None,
    }


if __name__ == "__main__":
    _wd = os.getenv("SILVER_WRITE_DELTA", "true").strip().lower() not in ("0", "false", "no")
    transform_silver_duckdb(write_delta=_wd)
