"""
End-to-End Pipeline Orchestrator (Bronze Validate -> Silver -> Gold -> Train -> Gold Validate).
Stops immediately on the first non-zero exit code. Does NOT crawl TMDb by default.

Usage:
    python run_pipeline.py                              # Full ETL + ML training + validation
    python run_pipeline.py --skip-train                 # ETL & validation only
    python run_pipeline.py --sandbox-dir data/sample_run  # Isolated run (never touches real data/ or models/)
"""

import argparse
import os
import subprocess
import sys
import time

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src", "pipeline"))
from pipeline_lock import PipelineLockBusyError, acquire_pipeline_lock, default_lock_path


def run_step(label: str, script_rel: str, env: dict) -> None:
    script_path = os.path.join(PROJECT_ROOT, script_rel)
    print(f"\n{'=' * 72}\n[PIPELINE] {label} ({script_rel})\n{'=' * 72}", flush=True)
    t0 = time.perf_counter()
    proc = subprocess.run([sys.executable, script_path], cwd=PROJECT_ROOT, env=env, check=False)
    elapsed = round(time.perf_counter() - t0, 2)
    if proc.returncode != 0:
        print(f"[PIPELINE FAILED] Step '{label}' exited with code {proc.returncode} after {elapsed}s.", flush=True)
        sys.exit(proc.returncode)
    print(f"[PIPELINE OK] {label} completed in {elapsed}s.", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Run the Movie Lakehouse Medallion & ML pipeline.")
    parser.add_argument(
        "--engine",
        type=str,
        default="pandas",
        choices=["pandas", "duckdb"],
        help="Silver ETL execution engine: 'pandas' (default) or 'duckdb' (DuckDB SQL + Delta Lake).",
    )
    parser.add_argument(
        "--skip-train",
        action="store_true",
        help="Skip recommender and sentiment model retraining.",
    )
    parser.add_argument(
        "--sandbox-dir",
        type=str,
        default="",
        help=(
            "Optional isolated root directory containing raw/ (Bronze). "
            "Writes silver/, gold/, models/, and sentiment_split_ids.json strictly inside this directory "
            "without touching production data/ or models/."
        ),
    )
    args = parser.parse_args()

    env = os.environ.copy()
    if args.sandbox_dir:
        sb_root = os.path.abspath(args.sandbox_dir)
        env["BRONZE_DIR"] = os.path.join(sb_root, "raw")
        env["RAW_DIR"] = os.path.join(sb_root, "raw")
        env["SILVER_DIR"] = os.path.join(sb_root, "silver")
        env["GOLD_DIR"] = os.path.join(sb_root, "gold")
        env["MODELS_DIR"] = os.path.join(sb_root, "models")
        env["SPLIT_IDS_PATH"] = os.path.join(sb_root, "sentiment_split_ids.json")
        print(f"[PIPELINE] Isolated sandbox mode enabled: {sb_root}", flush=True)

    silver_script = (
        "src/pipeline/transform_silver_duckdb.py"
        if args.engine == "duckdb"
        else "src/pipeline/transform_silver.py"
    )
    steps = [
        ("1/7 Validate Bronze", "src/ingestion/validate_bronze.py"),
        (f"2/7 Transform Silver ({args.engine})", silver_script),
        ("3/7 Validate Silver", "src/pipeline/validate_silver.py"),
        ("4/7 Build Gold Features", "src/pipeline/build_gold.py"),
    ]
    if not args.skip_train:
        steps += [
            ("5/7 Train Recommender", "src/models/train_recommendation.py"),
            ("6/7 Train Sentiment (Variant B)", "src/models/train_sentiment.py"),
        ]
    steps.append(("7/7 Validate Gold & Models", "src/models/validate_gold.py"))

    bronze_dir = env.get("BRONZE_DIR", os.path.join(PROJECT_ROOT, "data", "raw"))
    env["PIPELINE_LOCK_HELD"] = "1"
    t_start = time.perf_counter()
    try:
        with acquire_pipeline_lock(default_lock_path(bronze_dir), owner="run_pipeline"):
            for label, script_rel in steps:
                run_step(label, script_rel, env=env)
    except PipelineLockBusyError as exc:
        print(f"[PIPELINE LOCK BUSY] {exc}", file=sys.stderr, flush=True)
        sys.exit(2)

    total_sec = round(time.perf_counter() - t_start, 2)
    print(f"\n{'=' * 72}\nALL PIPELINE STEPS SUCCEEDED in {total_sec}s.\n{'=' * 72}", flush=True)


if __name__ == "__main__":
    main()
