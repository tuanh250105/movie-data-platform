"""
Silver Layer ETL Transformation Script.
Transforms raw Bronze datasets (data/raw/) into clean, standardized Silver Layer tables (data/silver/):
1. Type-safe ID normalization before deduplication on movie ID and review ID
2. Data Type Casting (Date, Double, Int, Float)
3. JSON Flattening (Extracting clean names from genres, cast, crew, keywords)
4. Multi-Task Crew Role Extraction (Director, Writer, Screenplay, Producer)
5. Text Normalization and Sentiment Label Standardization
6. Atomic writes (.tmp + os.replace) in Parquet and CSV formats + Referential Integrity Report.
"""

import os
import sys
import json
import numpy as np
import pandas as pd
from typing import Set

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
INGESTION_DIR = os.path.join(PROJECT_ROOT, "src", "ingestion")
if INGESTION_DIR not in sys.path:
    sys.path.insert(0, INGESTION_DIR)

from bronze_sync import sync_and_load_bronze_table

BRONZE_DIR = os.getenv("BRONZE_DIR", os.path.join(PROJECT_ROOT, "data", "raw"))
SILVER_DIR = os.getenv("SILVER_DIR", os.path.join(PROJECT_ROOT, "data", "silver"))

os.makedirs(SILVER_DIR, exist_ok=True)


def atomic_write_parquet(df: pd.DataFrame, path: str, compression: str = "snappy", **kwargs) -> None:
    """Atomically writes a DataFrame to Snappy Parquet via a .tmp file and os.replace."""
    tmp_path = f"{path}.tmp"
    df.to_parquet(tmp_path, index=False, compression=compression, **kwargs)
    os.replace(tmp_path, path)


def atomic_write_csv(df: pd.DataFrame, path: str) -> None:
    """Atomically writes a DataFrame to CSV via a .tmp file and os.replace."""
    tmp_path = f"{path}.tmp"
    df.to_csv(tmp_path, index=False)
    os.replace(tmp_path, path)


def safe_parse_json_names(json_str: str) -> str:
    """Helper to extract clean comma-separated names from TMDb JSON strings."""
    if not json_str or pd.isna(json_str) or json_str == "[]":
        return ""
    try:
        data = json.loads(json_str)
        if isinstance(data, list):
            names = [item.get("name", "") for item in data if isinstance(item, dict) and item.get("name")]
            return ", ".join(names)
    except Exception:
        pass
    return ""


def extract_crew_by_jobs(json_str: str, target_jobs: Set[str]) -> str:
    """Extracts comma-separated crew names matching specific target job roles."""
    if not json_str or pd.isna(json_str) or json_str == "[]":
        return ""
    try:
        data = json.loads(json_str)
        if isinstance(data, list):
            names = [
                item.get("name", "")
                for item in data
                if isinstance(item, dict) and item.get("job") in target_jobs and item.get("name")
            ]
            return ", ".join(list(dict.fromkeys(names)))  # Deduplicate names preserving order
    except Exception:
        pass
    return ""


def load_bronze_dataset(base_name: str) -> pd.DataFrame:
    """Synchronizes (if CSV is newer than Parquet) and loads dataset from Bronze layer."""
    return sync_and_load_bronze_table(BRONZE_DIR, base_name)


def transform_silver_layer():
    print("Starting Silver Layer ETL Transformation...\n", flush=True)
    os.makedirs(SILVER_DIR, exist_ok=True)

    # Load all 4 required Bronze datasets upfront — never silently skip missing or empty tables
    required_tables = ["movies_metadata", "credits", "keywords", "reviews"]
    raw_tables = {}
    for tbl_name in required_tables:
        df_raw = load_bronze_dataset(tbl_name)
        if df_raw is None:
            raise FileNotFoundError(
                f"Missing required Bronze dataset '{tbl_name}' in {BRONZE_DIR} (neither .parquet nor .csv found)."
            )
        if len(df_raw) == 0:
            raise ValueError(f"Bronze dataset '{tbl_name}' in {BRONZE_DIR} is empty (0 rows)!")
        raw_tables[tbl_name] = df_raw

    # 1. Transform Movies Metadata (silver_movies)
    df_movies = raw_tables["movies_metadata"]
    print("[Silver 1/4] Processing Movies Metadata...", flush=True)
    initial_len = len(df_movies)

    # Cast ID FIRST, deduplicate SECOND (prevents "123" vs "123.0" divergence)
    df_movies["id"] = pd.to_numeric(df_movies["id"], errors="coerce")
    df_movies = df_movies.dropna(subset=["id"]).copy()
    df_movies["id"] = df_movies["id"].astype("Int64")

    # Cross-media_type conflict guard (refresher --engine pandas path):
    # Preserve the first-seen media_type for any duplicate id and log conflicts without overwriting.
    if "media_type" in df_movies.columns:
        seen_mt = {}
        conflicts = []
        keep_mask = []
        for idx_row, row in df_movies[["id", "media_type"]].iterrows():
            rid = int(row["id"])
            mt = str(row["media_type"]).strip().lower() if pd.notna(row["media_type"]) else ""
            if rid not in seen_mt:
                seen_mt[rid] = mt
                keep_mask.append(True)
            else:
                if seen_mt[rid] and mt and seen_mt[rid] != mt:
                    conflicts.append({
                        "source": "transform_silver_pandas",
                        "id": rid,
                        "existing_media_type": seen_mt[rid],
                        "incoming_media_type": mt,
                    })
                    print(
                        f"[Silver Pandas Guard] WARNING: Cross-media_type conflict on id={rid} "
                        f"(existing={seen_mt[rid]}, incoming={mt}); preserving existing record.",
                        flush=True,
                    )
                keep_mask.append(False)
        if conflicts:
            conflict_log = os.getenv("MEDIA_TYPE_CONFLICTS_LOG", "")
            if conflict_log:
                os.makedirs(os.path.dirname(os.path.abspath(conflict_log)), exist_ok=True)
                with open(conflict_log, "a", encoding="utf-8") as cf:
                    for item in conflicts:
                        cf.write(json.dumps(item, ensure_ascii=False) + "\n")
        df_movies = df_movies.loc[keep_mask].copy()
    else:
        df_movies = df_movies.drop_duplicates(subset=["id"]).copy()

    if len(df_movies) == 0:
        raise ValueError("silver_movies is empty after cleaning!")

    # Data Type Casting & Cleaning
    df_movies["budget"] = pd.to_numeric(df_movies["budget"], errors="coerce").fillna(0.0)
    df_movies["revenue"] = pd.to_numeric(df_movies["revenue"], errors="coerce").fillna(0.0)
    df_movies["runtime"] = pd.to_numeric(df_movies["runtime"], errors="coerce").fillna(0).astype(int)
    df_movies["popularity"] = pd.to_numeric(df_movies["popularity"], errors="coerce").fillna(0.0)
    df_movies["vote_average"] = pd.to_numeric(df_movies["vote_average"], errors="coerce").fillna(0.0)
    df_movies["vote_count"] = pd.to_numeric(df_movies["vote_count"], errors="coerce").fillna(0).astype(int)
    df_movies["release_date"] = pd.to_datetime(df_movies["release_date"], errors="coerce").dt.strftime("%Y-%m-%d")
    df_movies["original_language"] = (
        df_movies["original_language"].fillna("en").astype(str).str.strip().str.lower().replace({"cn": "zh"})
    )

    # JSON Flattening
    df_movies["genres_clean"] = df_movies["genres"].apply(safe_parse_json_names)
    df_movies["production_companies_clean"] = df_movies["production_companies"].apply(safe_parse_json_names)
    df_movies["production_countries_clean"] = df_movies["production_countries"].apply(safe_parse_json_names)

    # Fill text NA & normalize newlines (prevents multiline row splitting in Power BI / CSV tools)
    df_movies["overview"] = (
        df_movies["overview"].fillna("").astype(str).str.replace(r"[\r\n]+", " ", regex=True).str.strip()
    )
    df_movies["tagline"] = (
        df_movies["tagline"].fillna("").astype(str).str.replace(r"[\r\n]+", " ", regex=True).str.strip()
    )
    df_movies["title"] = df_movies["title"].fillna("Unknown Title").astype(str).str.strip()

    # Atomic save to Silver Parquet & CSV
    out_parquet = os.path.join(SILVER_DIR, "silver_movies.parquet")
    out_csv = os.path.join(SILVER_DIR, "silver_movies.csv")
    atomic_write_parquet(df_movies, out_parquet)
    atomic_write_csv(df_movies, out_csv)
    print(f"Created silver_movies ({len(df_movies)} clean records, removed {initial_len - len(df_movies)} duplicates)")

    # 2. Transform Credits (silver_credits)
    df_credits = raw_tables["credits"]
    print("[Silver 2/4] Processing Credits (Cast & Expanded Crew)...", flush=True)
    df_credits["id"] = pd.to_numeric(df_credits["id"], errors="coerce")
    df_credits = df_credits.dropna(subset=["id"]).copy()
    df_credits["id"] = df_credits["id"].astype("Int64")
    df_credits = df_credits.drop_duplicates(subset=["id"]).copy()

    if len(df_credits) == 0:
        raise ValueError("silver_credits is empty after cleaning!")

    # Extract Cast Names & Multi-task Crew Roles
    df_credits["top_cast_clean"] = df_credits["cast"].apply(safe_parse_json_names)
    df_credits["director_clean"] = df_credits["crew"].apply(lambda s: extract_crew_by_jobs(s, {"Director"}))
    df_credits["writers_producers_clean"] = df_credits["crew"].apply(
        lambda s: extract_crew_by_jobs(s, {"Writer", "Screenplay", "Producer", "Executive Producer"})
    )
    df_credits["all_crew_clean"] = df_credits["crew"].apply(safe_parse_json_names)

    out_parquet = os.path.join(SILVER_DIR, "silver_credits.parquet")
    out_csv = os.path.join(SILVER_DIR, "silver_credits.csv")
    atomic_write_parquet(df_credits, out_parquet)
    atomic_write_csv(df_credits, out_csv)
    print(f"Created silver_credits ({len(df_credits)} clean records)")

    # 3. Transform Keywords (silver_keywords)
    df_kw = raw_tables["keywords"]
    print("[Silver 3/4] Processing Keywords...", flush=True)
    df_kw["id"] = pd.to_numeric(df_kw["id"], errors="coerce")
    df_kw = df_kw.dropna(subset=["id"]).copy()
    df_kw["id"] = df_kw["id"].astype("Int64")
    df_kw = df_kw.drop_duplicates(subset=["id"]).copy()

    if len(df_kw) == 0:
        raise ValueError("silver_keywords is empty after cleaning!")

    df_kw["keywords_clean"] = df_kw["keywords"].apply(safe_parse_json_names)

    out_parquet = os.path.join(SILVER_DIR, "silver_keywords.parquet")
    out_csv = os.path.join(SILVER_DIR, "silver_keywords.csv")
    atomic_write_parquet(df_kw, out_parquet)
    atomic_write_csv(df_kw, out_csv)
    print(f"Created silver_keywords ({len(df_kw)} clean records)")

    # 4. Transform Reviews (silver_reviews)
    df_rev = raw_tables["reviews"].copy()
    print("[Silver 4/4] Processing User Reviews (Sentiment Dataset)...", flush=True)
    initial_rev_len = len(df_rev)

    df_rev["movieId"] = pd.to_numeric(df_rev["movieId"], errors="coerce")
    df_rev = df_rev.dropna(subset=["movieId", "review_id"]).copy()
    df_rev["movieId"] = df_rev["movieId"].astype("Int64")
    df_rev["review_id"] = df_rev["review_id"].astype(str).str.strip()
    df_rev = df_rev[df_rev["review_id"] != ""].copy()
    df_rev = df_rev.drop_duplicates(subset=["review_id"]).copy()

    # Clean movie_title & review_text, normalize newlines, keep len(review_text) > 20 (preserves 14,618 parity)
    df_rev["movie_title"] = df_rev["movie_title"].fillna("").astype(str).str.strip()
    df_rev["review_text"] = (
        df_rev["review_text"].fillna("").astype(str).str.replace(r"[\r\n]+", " ", regex=True).str.strip()
    )
    df_rev = df_rev[df_rev["review_text"].str.len() > 20].copy()

    if len(df_rev) == 0:
        raise ValueError("silver_reviews is empty after cleaning!")

    # Load optional Bronze rating-null audit flags (identifies historical 7.0 rows where author_details.rating is None)
    flags_path = os.path.join(BRONZE_DIR, "reviews_rating_flags.csv")
    null_flagged_ids: Set[str] = set()
    if os.path.exists(flags_path) and os.path.getsize(flags_path) > 0:
        df_flags = pd.read_csv(flags_path, dtype=str, low_memory=False)
        required_flag_cols = {"review_id", "rating_is_null"}
        if not required_flag_cols.issubset(df_flags.columns):
            raise ValueError(
                f"Malformed reviews_rating_flags.csv: missing columns {required_flag_cols - set(df_flags.columns)}"
            )
        is_null_mask = (
            df_flags["rating_is_null"]
            .fillna("")
            .astype(str)
            .str.strip()
            .str.lower()
            .isin({"true", "1"})
        )
        null_flagged_ids = set(
            df_flags.loc[is_null_mask, "review_id"].dropna().astype(str).str.strip()
        ) - {""}
        print(
            f"  [Reviews Flags] Loaded {len(df_flags)} row(s) from reviews_rating_flags.csv "
            f"({len(null_flagged_ids)} flagged rating_is_null=True).",
            flush=True,
        )
    else:
        print(
            "  [Reviews Flags] reviews_rating_flags.csv missing or empty; using raw rating column only.",
            flush=True,
        )

    # True user-rating availability flag (eliminates legacy fillna(7.0) distortion)
    raw_rating_num = pd.to_numeric(df_rev["rating"], errors="coerce")
    df_rev["has_user_rating"] = (
        raw_rating_num.notna() & (~df_rev["review_id"].isin(null_flagged_ids))
    ).astype(bool)

    # Honest rating (NaN when unrated) & tri-state sentiment_label ("positive" / "negative" / "unlabeled")
    df_rev["rating"] = raw_rating_num.where(df_rev["has_user_rating"], np.nan).astype("float64")
    raw_rating_safe = raw_rating_num.fillna(0.0)
    df_rev["sentiment_label"] = np.where(
        ~df_rev["has_user_rating"],
        "unlabeled",
        np.where(raw_rating_safe >= 6.0, "positive", "negative"),
    )
    df_rev["sentiment"] = df_rev["sentiment_label"]

    out_parquet = os.path.join(SILVER_DIR, "silver_reviews.parquet")
    out_csv = os.path.join(SILVER_DIR, "silver_reviews.csv")
    atomic_write_parquet(df_rev, out_parquet)
    atomic_write_csv(df_rev, out_csv)

    rated_cnt = int(df_rev["has_user_rating"].sum())
    unrated_cnt = int((~df_rev["has_user_rating"]).sum())
    pos_cnt = int((df_rev["sentiment_label"] == "positive").sum())
    neg_cnt = int((df_rev["sentiment_label"] == "negative").sum())
    print(
        f"Created silver_reviews ({len(df_rev)} clean records, removed {initial_rev_len - len(df_rev)} noisy records | "
        f"rated={rated_cnt} [pos={pos_cnt}, neg={neg_cnt}], unlabeled={unrated_cnt})"
    )

    # 5. Referential Integrity Report across Silver tables
    movie_ids = set(df_movies["id"].astype(int))
    credit_ids = set(df_credits["id"].astype(int))
    keyword_ids = set(df_kw["id"].astype(int))
    review_movie_ids = set(df_rev["movieId"].astype(int))

    credits_not_in_movies = credit_ids - movie_ids
    movies_missing_in_credits = movie_ids - credit_ids
    keywords_not_in_movies = keyword_ids - movie_ids
    movies_missing_in_keywords = movie_ids - keyword_ids
    reviews_orphan_movie_ids = review_movie_ids - movie_ids
    reviews_orphan_rows = int((~df_rev["movieId"].astype(int).isin(movie_ids)).sum())

    print("\n[Silver Referential Integrity Report]", flush=True)
    print(
        f"  - silver_credits vs silver_movies : "
        f"{len(credits_not_in_movies)} orphan credit ID(s) not in silver_movies | "
        f"{len(movies_missing_in_credits)} movie ID(s) missing in silver_credits"
    )
    print(
        f"  - silver_keywords vs silver_movies: "
        f"{len(keywords_not_in_movies)} orphan keyword ID(s) not in silver_movies | "
        f"{len(movies_missing_in_keywords)} movie ID(s) missing in silver_keywords"
    )
    print(
        f"  - silver_reviews vs silver_movies : "
        f"{len(reviews_orphan_movie_ids)} orphan movieId(s) ({reviews_orphan_rows} review row(s)) not in silver_movies"
    )

    print("\nSilver Layer ETL Transformation Completed.")


if __name__ == "__main__":
    transform_silver_layer()
