"""
Silver Layer Inspection and Validation Script.
Validates cleaned Parquet tables in data/silver/ for table presence,
3-table movie parity, Bronze-to-Silver ID parity (including newer CSV sync awareness),
deduplication, foreign key integrity, quality thresholds, and outputs silver_manifest.json.
"""

import argparse
import os
import sys
import json
import time
import pandas as pd
from typing import Any, Dict, List, Set

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
BRONZE_DIR = os.getenv("BRONZE_DIR", os.path.join(PROJECT_ROOT, "data", "raw"))
SILVER_DIR = os.getenv("SILVER_DIR", os.path.join(PROJECT_ROOT, "data", "silver"))
MANIFEST_PATH = os.path.join(SILVER_DIR, "silver_manifest.json")


def validate_silver_layer(bronze_dir: str = None, silver_dir: str = None, write_manifest: bool = None) -> Dict[str, Any]:
    global BRONZE_DIR, SILVER_DIR, MANIFEST_PATH
    if bronze_dir:
        BRONZE_DIR = os.path.abspath(bronze_dir)
    if silver_dir:
        SILVER_DIR = os.path.abspath(silver_dir)
    MANIFEST_PATH = os.path.join(SILVER_DIR, "silver_manifest.json")
    if write_manifest is None:
        w_env = os.getenv("SILVER_MANIFEST_WRITE", os.getenv("MANIFEST_WRITE", "1")).strip().lower()
        write_manifest = w_env not in ("0", "false", "no")

    print("Inspecting and validating Silver Layer data storage...\n")
    if write_manifest:
        os.makedirs(SILVER_DIR, exist_ok=True)
    elif not os.path.isdir(SILVER_DIR):
        print(f"[Validation Error] Silver directory does not exist: {SILVER_DIR}")
        sys.exit(1)

    tables = [
        ("silver_movies", "silver_movies.parquet"),
        ("silver_credits", "silver_credits.parquet"),
        ("silver_keywords", "silver_keywords.parquet"),
        ("silver_reviews", "silver_reviews.parquet"),
    ]

    table_records: List[Dict[str, Any]] = []
    dfs: Dict[str, pd.DataFrame] = {}
    errors: List[str] = []
    checks: Dict[str, Any] = {}

    ingestion_time = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    total_records = 0

    missing_tables: List[str] = []
    empty_tables: List[str] = []

    # 1. Load tables & Check 1 (tables_present)
    for table_name, filename in tables:
        filepath = os.path.join(SILVER_DIR, filename)
        if not os.path.exists(filepath):
            missing_tables.append(table_name)
            err = f"Missing Silver table file: {filename}"
            print(f"[Validation Error] {err}")
            errors.append(err)
            continue

        try:
            df = pd.read_parquet(filepath)
            dfs[table_name] = df
            row_count = len(df)
            col_count = len(df.columns)
            size_kb = round(os.path.getsize(filepath) / 1024, 2)
            total_records += row_count

            if row_count == 0:
                empty_tables.append(table_name)
                err = f"Silver table '{table_name}' is empty (0 rows)"
                print(f"[Validation Error] {err}")
                errors.append(err)

            table_records.append({
                "table_name": table_name,
                "file_name": filename,
                "row_count": row_count,
                "col_count": col_count,
                "columns": list(df.columns),
                "file_size_kb": size_kb,
                "transformed_at": ingestion_time,
                "layer": "Silver",
            })
            print(
                f"[Silver Verified] {table_name:20s} | Rows: {row_count:6d} | "
                f"Cols: {col_count:2d} | Size: {size_kb:8.2f} KB"
            )
        except Exception as e:
            err = f"Error inspecting {table_name}: {e}"
            print(f"[Validation Error] {err}")
            errors.append(err)

    checks["tables_present"] = {
        "passed": len(missing_tables) == 0 and len(empty_tables) == 0 and len(dfs) == len(tables),
        "present_tables": list(dfs.keys()),
        "missing_tables": missing_tables,
        "empty_tables": empty_tables,
    }

    # 2. Check 2 (movie_tables_parity): silver_movies, silver_credits, silver_keywords
    movie_tables = ["silver_movies", "silver_credits", "silver_keywords"]
    parity_check: Dict[str, Any] = {
        "passed": True,
        "row_counts": {},
        "id_set_equality": True,
        "mismatched_tables": [],
    }

    if all(tbl in dfs for tbl in movie_tables):
        counts = {tbl: len(dfs[tbl]) for tbl in movie_tables}
        parity_check["row_counts"] = counts
        if len(set(counts.values())) > 1:
            parity_check["passed"] = False
            err = f"Row count parity failed across Silver movie tables: {counts}"
            print(f"[Validation Error] {err}")
            errors.append(err)

        id_sets: Dict[str, Set[int]] = {
            tbl: set(pd.to_numeric(dfs[tbl]["id"], errors="coerce").dropna().astype(int))
            for tbl in movie_tables
        }
        base_ids = id_sets["silver_movies"]
        for tbl in movie_tables[1:]:
            diff = base_ids.symmetric_difference(id_sets[tbl])
            if diff:
                parity_check["passed"] = False
                parity_check["id_set_equality"] = False
                parity_check["mismatched_tables"].append(tbl)
                sample_diff = sorted(list(diff))[:10]
                err = (
                    f"ID set mismatch between silver_movies and {tbl}: "
                    f"{len(diff)} differing ID(s) (sample: {sample_diff})"
                )
                print(f"[Validation Error] {err}")
                errors.append(err)
    else:
        parity_check["passed"] = False
        err = f"Cannot verify movie_tables_parity; missing one or more of {movie_tables}"
        print(f"[Validation Error] {err}")
        errors.append(err)

    checks["movie_tables_parity"] = parity_check

    # 3. Check 3 (bronze_to_silver_parity): silver_movies IDs vs Bronze movies_metadata IDs
    b2s_check: Dict[str, Any] = {
        "passed": True,
        "bronze_unique_ids": 0,
        "silver_unique_ids": 0,
        "csv_newer_merged": False,
        "missing_in_silver_count": 0,
        "extra_in_silver_count": 0,
    }

    if "silver_movies" in dfs:
        silver_movie_ids = set(pd.to_numeric(dfs["silver_movies"]["id"], errors="coerce").dropna().astype(int))
        b2s_check["silver_unique_ids"] = len(silver_movie_ids)

        bronze_pq_path = os.path.join(BRONZE_DIR, "movies_metadata.parquet")
        bronze_csv_path = os.path.join(BRONZE_DIR, "movies_metadata.csv")

        if not os.path.exists(bronze_pq_path) and not os.path.exists(bronze_csv_path):
            b2s_check["passed"] = False
            err = f"Missing Bronze movies_metadata (.parquet and .csv) in {BRONZE_DIR} for parity check"
            print(f"[Validation Error] {err}")
            errors.append(err)
        else:
            try:
                bronze_ids: Set[int] = set()
                if os.path.exists(bronze_pq_path):
                    df_b_pq = pd.read_parquet(bronze_pq_path, columns=["id"])
                    bronze_ids |= set(pd.to_numeric(df_b_pq["id"], errors="coerce").dropna().astype(int))

                if os.path.exists(bronze_csv_path) and (
                    not os.path.exists(bronze_pq_path)
                    or os.path.getmtime(bronze_csv_path) > os.path.getmtime(bronze_pq_path)
                ):
                    b2s_check["csv_newer_merged"] = True
                    df_b_csv = pd.read_csv(bronze_csv_path, usecols=["id"], low_memory=False)
                    bronze_ids |= set(pd.to_numeric(df_b_csv["id"], errors="coerce").dropna().astype(int))

                b2s_check["bronze_unique_ids"] = len(bronze_ids)
                diff = bronze_ids.symmetric_difference(silver_movie_ids)
                if diff:
                    missing_in_silver = sorted(list(bronze_ids - silver_movie_ids))
                    extra_in_silver = sorted(list(silver_movie_ids - bronze_ids))
                    b2s_check["passed"] = False
                    b2s_check["missing_in_silver_count"] = len(missing_in_silver)
                    b2s_check["extra_in_silver_count"] = len(extra_in_silver)
                    err = (
                        f"Bronze-to-Silver ID parity failed ({len(diff)} differing ID(s)): "
                        f"missing_in_silver={len(missing_in_silver)} (sample: {missing_in_silver[:10]}), "
                        f"extra_in_silver={len(extra_in_silver)} (sample: {extra_in_silver[:10]})"
                    )
                    print(f"[Validation Error] {err}")
                    errors.append(err)
            except Exception as e:
                b2s_check["passed"] = False
                err = f"Error checking Bronze-to-Silver parity: {e}"
                print(f"[Validation Error] {err}")
                errors.append(err)
    else:
        b2s_check["passed"] = False

    checks["bronze_to_silver_parity"] = b2s_check

    # 4. Check 4 (deduplication): no null/duplicate IDs in movie tables or review_id in silver_reviews
    dedup_check: Dict[str, Any] = {
        "passed": True,
        "null_ids": {},
        "duplicate_ids": {},
    }

    for tbl in movie_tables:
        if tbl in dfs:
            null_cnt = int(dfs[tbl]["id"].isna().sum())
            dup_cnt = int(dfs[tbl]["id"].dropna().duplicated().sum())
            dedup_check["null_ids"][tbl] = null_cnt
            dedup_check["duplicate_ids"][tbl] = dup_cnt
            if null_cnt > 0 or dup_cnt > 0:
                dedup_check["passed"] = False
                err = f"Deduplication/PK violation in {tbl}: null_ids={null_cnt}, duplicate_ids={dup_cnt}"
                print(f"[Validation Error] {err}")
                errors.append(err)

    if "silver_reviews" in dfs:
        rev_series = dfs["silver_reviews"]["review_id"]
        null_or_empty_rev = int((rev_series.isna() | (rev_series.astype(str).str.strip() == "")).sum())
        clean_rev_ids = rev_series.dropna().astype(str).str.strip()
        clean_rev_ids = clean_rev_ids[clean_rev_ids != ""]
        dup_rev = int(clean_rev_ids.duplicated().sum())
        dedup_check["null_ids"]["silver_reviews"] = null_or_empty_rev
        dedup_check["duplicate_ids"]["silver_reviews"] = dup_rev
        if null_or_empty_rev > 0 or dup_rev > 0:
            dedup_check["passed"] = False
            err = (
                f"Deduplication/PK violation in silver_reviews: "
                f"null_or_empty_review_ids={null_or_empty_rev}, duplicate_review_ids={dup_rev}"
            )
            print(f"[Validation Error] {err}")
            errors.append(err)

    checks["deduplication"] = dedup_check

    # 5. Check 5 (foreign_key): all silver_reviews["movieId"] belong to silver_movies["id"]
    fk_check: Dict[str, Any] = {
        "passed": True,
        "null_movie_ids": 0,
        "orphan_movie_ids_count": 0,
        "orphan_review_rows": 0,
    }

    if "silver_reviews" in dfs and "silver_movies" in dfs:
        movie_ids_set = set(pd.to_numeric(dfs["silver_movies"]["id"], errors="coerce").dropna().astype(int))
        rev_movie_num = pd.to_numeric(dfs["silver_reviews"]["movieId"], errors="coerce")
        null_fk = int(rev_movie_num.isna().sum())
        valid_rev_movie_ids = rev_movie_num.dropna().astype(int)
        orphan_ids = sorted(list(set(valid_rev_movie_ids) - movie_ids_set))
        orphan_rows = int((~valid_rev_movie_ids.isin(movie_ids_set)).sum())

        fk_check["null_movie_ids"] = null_fk
        fk_check["orphan_movie_ids_count"] = len(orphan_ids)
        fk_check["orphan_review_rows"] = orphan_rows

        if null_fk > 0 or orphan_ids:
            fk_check["passed"] = False
            err = (
                f"Foreign key violation in silver_reviews: null_movieIds={null_fk}, "
                f"orphan_movieIds={len(orphan_ids)} ({orphan_rows} review rows), sample={orphan_ids[:10]}"
            )
            print(f"[Validation Error] {err}")
            errors.append(err)
    else:
        fk_check["passed"] = False

    checks["foreign_key"] = fk_check

    # 6. Check 6 (quality_thresholds): unknown_title < 1.0% (0.01) and empty_overview < 2.0% (0.02)
    quality_check: Dict[str, Any] = {
        "passed": True,
        "unknown_title_rate": 0.0,
        "unknown_title_threshold": 0.01,
        "empty_overview_rate": 0.0,
        "empty_overview_threshold": 0.02,
    }

    if "silver_movies" in dfs and len(dfs["silver_movies"]) > 0:
        df_m = dfs["silver_movies"]
        title_clean = df_m["title"].fillna("").astype(str).str.strip()
        unknown_title_rate = float(((title_clean == "") | (title_clean == "Unknown Title")).mean())

        overview_clean = df_m["overview"].fillna("").astype(str).str.strip()
        empty_overview_rate = float((overview_clean == "").mean())

        quality_check["unknown_title_rate"] = round(unknown_title_rate, 6)
        quality_check["empty_overview_rate"] = round(empty_overview_rate, 6)

        if unknown_title_rate >= 0.01:
            quality_check["passed"] = False
            err = (
                f"Quality threshold violated: unknown/empty title rate is "
                f"{unknown_title_rate * 100:.2f}% (threshold < 1.00%)"
            )
            print(f"[Validation Error] {err}")
            errors.append(err)

        if empty_overview_rate >= 0.02:
            quality_check["passed"] = False
            err = (
                f"Quality threshold violated: empty overview rate is "
                f"{empty_overview_rate * 100:.2f}% (threshold < 2.00%)"
            )
            print(f"[Validation Error] {err}")
            errors.append(err)
    else:
        quality_check["passed"] = False

    checks["quality_thresholds"] = quality_check

    # 7. Check 7 (reviews_rating_integrity): has_user_rating, rating NULL honesty, tri-state labels & flags sync
    rev_integrity_check: Dict[str, Any] = {
        "passed": True,
        "total_reviews": 0,
        "rated_reviews_count": 0,
        "unrated_reviews_count": 0,
        "positive_count": 0,
        "negative_count": 0,
        "unlabeled_count": 0,
        "flags_file_applied": False,
        "flagged_null_ids_in_silver": 0,
        "violations": {},
    }

    if "silver_reviews" in dfs and len(dfs["silver_reviews"]) > 0:
        df_r = dfs["silver_reviews"]
        rev_integrity_check["total_reviews"] = len(df_r)
        required_rev_cols = {
            "review_id", "movieId", "review_text", "sentiment", "rating", "has_user_rating", "sentiment_label"
        }
        missing_rev_cols = sorted(list(required_rev_cols - set(df_r.columns)))
        if missing_rev_cols:
            rev_integrity_check["passed"] = False
            rev_integrity_check["violations"]["missing_columns"] = missing_rev_cols
            err = f"Missing required column(s) in silver_reviews: {missing_rev_cols}"
            print(f"[Validation Error] {err}")
            errors.append(err)
        else:
            has_rating_nulls = int(df_r["has_user_rating"].isna().sum())
            is_bool_col = bool(pd.api.types.is_bool_dtype(df_r["has_user_rating"]))
            valid_labels = {"positive", "negative", "unlabeled"}
            invalid_label_cnt = int((~df_r["sentiment_label"].isin(valid_labels)).sum())

            rated_mask = df_r["has_user_rating"].fillna(False).astype(bool)
            unrated_mask = ~rated_mask

            rated_ratings = pd.to_numeric(df_r.loc[rated_mask, "rating"], errors="coerce")
            rated_null_rating_cnt = int(rated_ratings.isna().sum())
            unrated_non_null_rating_cnt = int(df_r.loc[unrated_mask, "rating"].notna().sum())
            unrated_wrong_label_cnt = int((df_r.loc[unrated_mask, "sentiment_label"] != "unlabeled").sum())

            flags_path = os.path.join(BRONZE_DIR, "reviews_rating_flags.csv")
            flagged_null_leakage_cnt = 0
            if os.path.exists(flags_path) and os.path.getsize(flags_path) > 0:
                rev_integrity_check["flags_file_applied"] = True
                df_flags = pd.read_csv(flags_path, dtype=str, low_memory=False)
                if {"review_id", "rating_is_null"}.issubset(df_flags.columns):
                    is_null_flag = (
                        df_flags["rating_is_null"]
                        .fillna("")
                        .astype(str)
                        .str.strip()
                        .str.lower()
                        .isin({"true", "1"})
                    )
                    null_flag_ids = set(
                        df_flags.loc[is_null_flag, "review_id"].dropna().astype(str).str.strip()
                    ) - {""}
                    in_null_flags = df_r["review_id"].astype(str).str.strip().isin(null_flag_ids)
                    rev_integrity_check["flagged_null_ids_in_silver"] = int(in_null_flags.sum())
                    flagged_null_leakage_cnt = int((in_null_flags & rated_mask).sum())

            rev_integrity_check["rated_reviews_count"] = int(rated_mask.sum())
            rev_integrity_check["unrated_reviews_count"] = int(unrated_mask.sum())
            rev_integrity_check["positive_count"] = int((df_r["sentiment_label"] == "positive").sum())
            rev_integrity_check["negative_count"] = int((df_r["sentiment_label"] == "negative").sum())
            rev_integrity_check["unlabeled_count"] = int((df_r["sentiment_label"] == "unlabeled").sum())

            violations = {
                "has_user_rating_nulls": has_rating_nulls,
                "has_user_rating_not_bool": 0 if is_bool_col else 1,
                "invalid_sentiment_label": invalid_label_cnt,
                "rated_null_rating": rated_null_rating_cnt,
                "unrated_non_null_rating": unrated_non_null_rating_cnt,
                "unrated_wrong_label": unrated_wrong_label_cnt,
                "flagged_null_marked_rated": flagged_null_leakage_cnt,
            }
            rev_integrity_check["violations"] = violations
            if any(v > 0 for v in violations.values()):
                rev_integrity_check["passed"] = False
                active_violations = {k: v for k, v in violations.items() if v > 0}
                err = f"Reviews rating/label integrity violation in silver_reviews: {active_violations}"
                print(f"[Validation Error] {err}")
                errors.append(err)
    else:
        rev_integrity_check["passed"] = False

    checks["reviews_rating_integrity"] = rev_integrity_check

    status = "SUCCESS" if not errors else "FAILED"

    manifest = {
        "pipeline_name": "Movies_Lakehouse_Silver_ETL",
        "timestamp": ingestion_time,
        "total_tables": len(table_records),
        "total_records": total_records,
        "status": status,
        "checks": checks,
        "errors": errors,
        "tables": table_records,
    }

    if write_manifest:
        tmp_manifest = f"{MANIFEST_PATH}.tmp"
        with open(tmp_manifest, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
        os.replace(tmp_manifest, MANIFEST_PATH)
        print(f"\nSilver Layer Manifest saved to: {MANIFEST_PATH} [Status: {status}]")
    else:
        print(f"\nSilver Layer Manifest write skipped (read-only mode) [Status: {status}]")

    if status == "FAILED":
        print(f"Silver Layer Validation FAILED with {len(errors)} error(s).")
        sys.exit(1)

    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Validate Silver Layer tables and write silver_manifest.json.")
    parser.add_argument("--sandbox-dir", type=str, default="", help="Optional sandbox root containing raw/ and silver/.")
    parser.add_argument("--no-write", action="store_true", help="Read-only validation (do not write manifest).")
    args = parser.parse_args()
    b_dir = os.path.join(os.path.abspath(args.sandbox_dir), "raw") if args.sandbox_dir else None
    s_dir = os.path.join(os.path.abspath(args.sandbox_dir), "silver") if args.sandbox_dir else None
    w_flag = False if args.no_write else None
    validate_silver_layer(bronze_dir=b_dir, silver_dir=s_dir, write_manifest=w_flag)
