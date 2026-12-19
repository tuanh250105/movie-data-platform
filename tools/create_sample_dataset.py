"""
Creates a compact ~500-movie Bronze sample dataset (all 6 tables + reviews_rating_flags.csv)
preserving exact 1:1 movie ID parity and review FK integrity for fast evaluator runs.

Usage:
    python tools/create_sample_dataset.py --movies 500 --output-dir data/sample_raw
"""

import argparse
import os
import pandas as pd

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def create_sample(source_dir: str, output_dir: str, n_movies: int = 500) -> None:
    os.makedirs(output_dir, exist_ok=True)
    df_meta = pd.read_parquet(os.path.join(source_dir, "movies_metadata.parquet"))
    # Prioritize popular movies so well-known titles (e.g. Batman, Inception) are included
    df_meta["vote_count_num"] = pd.to_numeric(df_meta["vote_count"], errors="coerce").fillna(0)
    sample_meta = df_meta.sort_values("vote_count_num", ascending=False).head(n_movies).drop(columns=["vote_count_num"])
    keep_ids = set(sample_meta["id"].astype(str))

    for tbl, id_col in [
        ("movies_metadata", "id"),
        ("credits", "id"),
        ("keywords", "id"),
        ("links", "movieId"),
        ("ratings", "movieId"),
        ("reviews", "movieId"),
    ]:
        df = pd.read_parquet(os.path.join(source_dir, f"{tbl}.parquet"))
        sub = df[df[id_col].astype(str).isin(keep_ids)].copy()
        sub.to_parquet(os.path.join(output_dir, f"{tbl}.parquet"), index=False, compression="snappy")
        sub.to_csv(os.path.join(output_dir, f"{tbl}.csv"), index=False)
        print(f"  Wrote {tbl:16s}: {len(sub):5d} rows")

    flags_src = os.path.join(source_dir, "reviews_rating_flags.csv")
    if os.path.exists(flags_src):
        df_rev = pd.read_parquet(os.path.join(output_dir, "reviews.parquet"))
        keep_rids = set(df_rev["review_id"].astype(str))
        df_flags = pd.read_csv(flags_src)
        sub_flags = df_flags[df_flags["review_id"].astype(str).isin(keep_rids)]
        sub_flags.to_csv(os.path.join(output_dir, "reviews_rating_flags.csv"), index=False)
        print(f"  Wrote reviews_rating_flags.csv: {len(sub_flags):5d} rows")

    print(f"Sample Bronze dataset ready at: {output_dir}")


def main():
    parser = argparse.ArgumentParser(description="Create compact Bronze sample dataset.")
    parser.add_argument("--source-dir", default=os.path.join(PROJECT_ROOT, "data", "raw"))
    parser.add_argument("--output-dir", default=os.path.join(PROJECT_ROOT, "data", "sample_raw"))
    parser.add_argument("--movies", type=int, default=500)
    args = parser.parse_args()
    create_sample(args.source_dir, args.output_dir, n_movies=args.movies)


if __name__ == "__main__":
    main()
