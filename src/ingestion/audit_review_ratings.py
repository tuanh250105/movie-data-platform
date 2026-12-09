"""
Audits all Bronze reviews with rating == 7.0 against TMDb GET /review/{review_id}
to distinguish genuine user-scored 7.0 ratings from null author_details.rating records
that were historically defaulted to 7.0.

Outputs: data/raw/reviews_rating_flags.csv (columns: review_id, rating_is_null, tmdb_rating)
Supports checkpoint resume and strictly respects TMDb API rate limits via get_tmdb().
"""

import csv
import os
import time
from typing import Dict
import pandas as pd

try:
    from .tmdb_client import get_tmdb
except ImportError:
    from tmdb_client import get_tmdb

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RAW_DATA_DIR = os.getenv("BRONZE_DIR", os.path.join(PROJECT_ROOT, "data", "raw"))
REVIEWS_CSV = os.path.join(RAW_DATA_DIR, "reviews.csv")
FLAGS_CSV = os.path.join(RAW_DATA_DIR, "reviews_rating_flags.csv")


def audit_seven_ratings() -> Dict[str, int]:
    if not os.path.exists(REVIEWS_CSV):
        raise FileNotFoundError(f"Missing Bronze reviews file: {REVIEWS_CSV}")

    df = pd.read_csv(REVIEWS_CSV, dtype=str, keep_default_na=False)
    df["rating_num"] = pd.to_numeric(df["rating"], errors="coerce")
    df_7 = df[df["rating_num"] == 7.0].drop_duplicates(subset=["review_id"]).copy()
    target_ids = df_7["review_id"].astype(str).str.strip().tolist()

    done: Dict[str, Dict[str, str]] = {}
    if os.path.exists(FLAGS_CSV):
        with open(FLAGS_CSV, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                rid = (row.get("review_id") or "").strip()
                if rid:
                    done[rid] = row

    pending_ids = [rid for rid in target_ids if rid not in done]
    print(
        f"[Rating Audit] Total rating==7.0 reviews: {len(target_ids)} | "
        f"Already audited: {len(done)} | Remaining: {len(pending_ids)}",
        flush=True,
    )

    write_header = not os.path.exists(FLAGS_CSV) or os.path.getsize(FLAGS_CSV) == 0
    t0 = time.time()

    if pending_ids:
        with open(FLAGS_CSV, "a", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(
                f, fieldnames=["review_id", "rating_is_null", "tmdb_rating"]
            )
            if write_header:
                writer.writeheader()

            for idx, rid in enumerate(pending_ids, 1):
                res = get_tmdb(f"/review/{rid}", delay_sec=0.08)
                if res and "id" in res:
                    ad_rating = (res.get("author_details") or {}).get("rating")
                    if ad_rating is None:
                        is_null_str = "True"
                        tmdb_r_str = ""
                    else:
                        is_null_str = "False"
                        tmdb_r_str = str(float(ad_rating))
                else:
                    # Deleted or unavailable review on TMDb; cannot confirm a real user rating
                    is_null_str = "True"
                    tmdb_r_str = "NOT_FOUND"

                row_out = {
                    "review_id": rid,
                    "rating_is_null": is_null_str,
                    "tmdb_rating": tmdb_r_str,
                }
                writer.writerow(row_out)
                done[rid] = row_out

                if idx % 100 == 0 or idx == len(pending_ids):
                    f.flush()
                if idx % 500 == 0 or idx == len(pending_ids):
                    elapsed = time.time() - t0
                    rate = idx / elapsed if elapsed > 0 else 0.0
                    eta = (len(pending_ids) - idx) / rate if rate > 0 else 0.0
                    print(
                        f"  Progress: {idx}/{len(pending_ids)} "
                        f"({elapsed:.1f}s elapsed, {rate:.2f} req/s, ETA {eta:.1f}s)",
                        flush=True,
                    )

    flags_df = pd.read_csv(FLAGS_CSV, dtype=str, keep_default_na=False)
    total_checked = len(flags_df)
    not_found_cnt = int((flags_df["tmdb_rating"] == "NOT_FOUND").sum())
    null_api_cnt = int(
        ((flags_df["rating_is_null"] == "True") & (flags_df["tmdb_rating"] == "")).sum()
    )
    real_rating_cnt = int((flags_df["rating_is_null"] == "False").sum())

    summary = {
        "total_7_reviews": total_checked,
        "rating_is_null_api": null_api_cnt,
        "not_found_404": not_found_cnt,
        "total_unrated_flagged": null_api_cnt + not_found_cnt,
        "genuine_rated": real_rating_cnt,
    }
    print("\n[Rating Audit Summary]", summary, flush=True)
    return summary


if __name__ == "__main__":
    audit_seven_ratings()
