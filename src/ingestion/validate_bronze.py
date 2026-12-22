"""
Bronze Layer Validation and Manifest Generator.
Inspects CSV & Parquet files in data/raw/ for row counts, columns,
ID parity, deduplication, foreign key integrity, null rates,
and outputs a bronze_manifest.json metadata file.
"""

import argparse
import os
import sys
import json
import time
import pandas as pd
from typing import Dict, List, Set

try:
    from .bronze_sync import sync_and_load_bronze_table
except ImportError:
    from bronze_sync import sync_and_load_bronze_table

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RAW_DATA_DIR = os.getenv("BRONZE_DIR", os.path.join(PROJECT_ROOT, "data", "raw"))
MANIFEST_PATH = os.path.join(RAW_DATA_DIR, "bronze_manifest.json")

def validate_bronze_layer(bronze_dir: str = None, write_manifest: bool = None) -> Dict:
    print("Inspecting and validating Bronze Layer data storage...\n")
    raw_dir = os.path.abspath(bronze_dir) if bronze_dir else RAW_DATA_DIR
    manifest_path = os.path.join(raw_dir, "bronze_manifest.json")
    if write_manifest is None:
        w_env = os.getenv("BRONZE_MANIFEST_WRITE", os.getenv("MANIFEST_WRITE", "1")).strip().lower()
        write_manifest = w_env not in ("0", "false", "no")

    if not os.path.isdir(raw_dir):
        print(f"[Validation Error] Bronze directory does not exist: {raw_dir}")
        print("Hint: Place raw datasets in data/raw/ or run with --sandbox-dir <path>.")
        sys.exit(1)

    tables = ["movies_metadata", "credits", "keywords", "links", "ratings", "reviews"]
    table_records = []
    ingestion_time = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    dfs: Dict[str, pd.DataFrame] = {}
    errors: List[str] = []
    checks: Dict[str, any] = {}

    # 1. Load data & sync parquet
    total_records = 0
    for tbl in tables:
        csv_file = f"{tbl}.csv"
        parquet_file = f"{tbl}.parquet"
        csv_path = os.path.join(raw_dir, csv_file)
        parquet_path = os.path.join(raw_dir, parquet_file)

        if not os.path.exists(csv_path) and not os.path.exists(parquet_path):
            err = f"Missing files for Bronze table: {tbl}"
            print(f"Warning: {err}")
            errors.append(err)
            continue

        try:
            df = sync_and_load_bronze_table(raw_dir, tbl)
            dfs[tbl] = df

            row_count = len(df)
            col_count = len(df.columns)
            csv_size_kb = round(os.path.getsize(csv_path) / 1024, 2) if os.path.exists(csv_path) else 0.0
            parquet_size_kb = round(os.path.getsize(parquet_path) / 1024, 2) if os.path.exists(parquet_path) else 0.0
            total_records += row_count
            
            table_records.append({
                "table_name": tbl,
                "file_name": parquet_file if os.path.exists(parquet_path) else csv_file,
                "parquet_file": parquet_file,
                "csv_file": csv_file,
                "row_count": row_count,
                "col_count": col_count,
                "columns": list(df.columns),
                "csv_size_kb": csv_size_kb,
                "parquet_size_kb": parquet_size_kb,
                "ingested_at": ingestion_time,
                "layer": "Bronze"
            })
            print(f"[Bronze Verified] {tbl:20s} | Rows: {row_count:6d} | Cols: {col_count:2d} | CSV: {csv_size_kb:8.2f} KB | Parquet: {parquet_size_kb:8.2f} KB")
        except Exception as e:
            err = f"Error reading table {tbl}: {e}"
            print(err)
            errors.append(err)

    # 2. Check 5-table parity (movies_metadata, credits, keywords, links, ratings)
    movie_tables = ["movies_metadata", "credits", "keywords", "links", "ratings"]
    parity_check = {"passed": True, "row_counts": {}, "id_set_equality": True, "mismatched_tables": []}
    
    if all(tbl in dfs for tbl in movie_tables):
        counts = {tbl: len(dfs[tbl]) for tbl in movie_tables}
        parity_check["row_counts"] = counts
        if len(set(counts.values())) > 1:
            parity_check["passed"] = False
            err = f"Row count parity failed across 5 movie tables: {counts}"
            print(f"[Validation Error] {err}")
            errors.append(err)

        # Set equality on movie IDs
        id_sets: Dict[str, Set[str]] = {}
        for tbl in movie_tables:
            col = "movieId" if tbl in ("links", "ratings") else "id"
            id_sets[tbl] = set(dfs[tbl][col].dropna().astype(str))

        base_set = id_sets["movies_metadata"]
        for tbl in movie_tables[1:]:
            diff = base_set.symmetric_difference(id_sets[tbl])
            if diff:
                parity_check["id_set_equality"] = False
                parity_check["mismatched_tables"].append(tbl)
                err = f"ID set mismatch between movies_metadata and {tbl}: {len(diff)} differing IDs (e.g. {list(diff)[:5]})"
                print(f"[Validation Error] {err}")
                errors.append(err)
    else:
        parity_check["passed"] = False
        err = f"Missing one or more required movie tables among {movie_tables}"
        errors.append(err)

    checks["exact_parity"] = parity_check

    # 3. Deduplication check
    dedup_check = {"passed": True, "movies_duplicate_ids": 0, "reviews_duplicate_ids": 0}
    if "movies_metadata" in dfs:
        dup_movies = int(dfs["movies_metadata"]["id"].duplicated().sum())
        dedup_check["movies_duplicate_ids"] = dup_movies
        if dup_movies > 0:
            dedup_check["passed"] = False
            err = f"Duplicate IDs found in movies_metadata: {dup_movies}"
            print(f"[Validation Error] {err}")
            errors.append(err)

    if "reviews" in dfs:
        dup_reviews = int(dfs["reviews"]["review_id"].duplicated().sum())
        dedup_check["reviews_duplicate_ids"] = dup_reviews
        if dup_reviews > 0:
            dedup_check["passed"] = False
            err = f"Duplicate review_ids found in reviews: {dup_reviews}"
            print(f"[Validation Error] {err}")
            errors.append(err)

    checks["deduplication"] = dedup_check

    # 4. Foreign key integrity for reviews
    fk_check = {"passed": True, "orphan_reviews": 0}
    if "reviews" in dfs and "movies_metadata" in dfs:
        movie_ids = set(dfs["movies_metadata"]["id"].dropna().astype(str))
        review_movie_ids = set(dfs["reviews"]["movieId"].dropna().astype(str))
        orphans = review_movie_ids - movie_ids
        fk_check["orphan_reviews"] = len(orphans)
        if orphans:
            fk_check["passed"] = False
            err = f"Foreign key violation: {len(orphans)} review movieIds do not exist in movies_metadata: {list(orphans)[:5]}"
            print(f"[Validation Error] {err}")
            errors.append(err)
    checks["foreign_key"] = fk_check

    # 5. Null rates check in movies_metadata (< 1.0%)
    null_check = {"passed": True, "null_rates": {}}
    if "movies_metadata" in dfs:
        for col in ["title", "overview", "poster_path"]:
            if col in dfs["movies_metadata"].columns:
                rate = float(dfs["movies_metadata"][col].isna().mean())
                null_check["null_rates"][col] = round(rate, 4)
                if rate >= 0.01:
                    null_check["passed"] = False
                    err = f"Null rate for '{col}' in movies_metadata is {rate*100:.2f}% (exceeds threshold 1.0%)"
                    print(f"[Validation Error] {err}")
                    errors.append(err)
    checks["null_rates"] = null_check

    status = "SUCCESS" if len(errors) == 0 else "FAILED"

    manifest = {
        "pipeline_name": "TMDb_Lakehouse_Bronze_Ingestion",
        "timestamp": ingestion_time,
        "total_tables": len(table_records),
        "total_records_ingested": total_records,
        "status": status,
        "checks": checks,
        "errors": errors,
        "tables": table_records
    }

    if write_manifest:
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
        print(f"\nIngestion Manifest saved to: {manifest_path} [Status: {status}]")
    else:
        print(f"\nIngestion Manifest write skipped (read-only mode) [Status: {status}]")

    if status == "FAILED":
        print(f"Bronze Layer Validation FAILED with {len(errors)} error(s).")
        sys.exit(1)

    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Validate Bronze Layer tables and write bronze_manifest.json.")
    parser.add_argument("--sandbox-dir", type=str, default="", help="Optional sandbox root containing raw/.")
    parser.add_argument("--no-write", action="store_true", help="Read-only validation (do not write manifest).")
    args = parser.parse_args()
    b_dir = os.path.join(os.path.abspath(args.sandbox_dir), "raw") if args.sandbox_dir else None
    w_flag = False if args.no_write else None
    validate_bronze_layer(bronze_dir=b_dir, write_manifest=w_flag)
