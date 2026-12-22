"""
Automated Live Data Refresh & Model Promotion Pipeline (Pha 4).
Orchestrates:
  1. (Optional) Incremental TMDb crawl (--crawl-target N)
  2. Bronze validation -> Silver ETL (--engine pandas|duckdb) -> Silver validation
  3. Gold feature store build
  4. Staging model retraining (Recommender + Sentiment Variant B) into a staging dir
  5. SLA regression gate (validate_gold.py on staging models)
  6. Atomic promotion to active models/ + version registration in models/registry.json
  7. Optional hot-reload signal to running Serving API (--reload-url)
  8. Writes models/refresh_status.json (and exits non-zero on failure for alerting).

Never overwrites active models/ if any SLA regression check fails!
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MODELS_SRC = os.path.join(PROJECT_ROOT, "src", "models")
if MODELS_SRC not in sys.path:
    sys.path.insert(0, MODELS_SRC)

from model_registry import ARTIFACT_FILES, compute_file_sha256, register_current_models
PIPELINE_SRC = os.path.dirname(os.path.abspath(__file__))
if PIPELINE_SRC not in sys.path:
    sys.path.insert(0, PIPELINE_SRC)
from pipeline_lock import PipelineLockBusyError, acquire_pipeline_lock, default_lock_path


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _write_status(models_dir: str, payload: dict) -> None:
    os.makedirs(models_dir, exist_ok=True)
    status_path = os.path.join(models_dir, "refresh_status.json")
    tmp = f"{status_path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    os.replace(tmp, status_path)


def _run(cmd, env):
    proc = subprocess.run(cmd, cwd=PROJECT_ROOT, env=env, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"Step failed ({proc.returncode}): {' '.join(cmd)}")


def run_refresh(
    engine: str = "duckdb",
    crawl_target: int = 0,
    reload_url: str = "",
    admin_token: str = "",
    sandbox_dir: str = "",
) -> dict:
    t0 = time.perf_counter()
    env = os.environ.copy()

    if sandbox_dir:
        sb = os.path.abspath(sandbox_dir)
        env["BRONZE_DIR"] = os.path.join(sb, "raw")
        env["RAW_DIR"] = os.path.join(sb, "raw")
        env["SILVER_DIR"] = os.path.join(sb, "silver")
        env["GOLD_DIR"] = os.path.join(sb, "gold")
        active_models_dir = os.path.join(sb, "models")
    else:
        active_models_dir = os.getenv("MODELS_DIR", os.path.join(PROJECT_ROOT, "models"))

    gold_dir = env.get("GOLD_DIR", os.path.join(PROJECT_ROOT, "data", "gold"))
    bronze_dir = env.get("BRONZE_DIR", os.path.join(PROJECT_ROOT, "data", "raw"))
    lock_path = default_lock_path(bronze_dir)
    status_payload = {
        "last_attempt_at": _utc_now(),
        "engine": engine,
        "status": "FAILED",
        "promoted_version": None,
        "error": None,
    }

    try:
        with acquire_pipeline_lock(lock_path, owner="refresh_pipeline"):
            env["PIPELINE_LOCK_HELD"] = "1"
            if crawl_target > 0:
                _run(
                    [sys.executable, "src/ingestion/tmdb_crawler.py", "--mode", "streams", "--limit", str(crawl_target)],
                    env=env,
                )

            _run([sys.executable, "src/ingestion/validate_bronze.py"], env=env)
            silver_script = "src/pipeline/transform_silver_duckdb.py" if engine == "duckdb" else "src/pipeline/transform_silver.py"
            _run([sys.executable, silver_script], env=env)
            _run([sys.executable, "src/pipeline/validate_silver.py"], env=env)
            _run([sys.executable, "src/pipeline/build_gold.py"], env=env)

            # Train & validate into an isolated staging directory before promoting to active models/
            with tempfile.TemporaryDirectory(prefix="model_staging_") as staging_models:
                stage_env = env.copy()
                stage_env["MODELS_DIR"] = staging_models
                stage_env["SPLIT_IDS_PATH"] = os.path.join(staging_models, "sentiment_split_ids.json")

                _run([sys.executable, "src/models/train_recommendation.py"], env=stage_env)
                _run([sys.executable, "src/models/train_sentiment.py"], env=stage_env)
                _run([sys.executable, "src/models/validate_gold.py"], env=stage_env)

                # All SLA checks passed -> atomically promote staging artifacts to active_models_dir
                os.makedirs(active_models_dir, exist_ok=True)
                for fname in ARTIFACT_FILES:
                    src = os.path.join(staging_models, fname)
                    dst = os.path.join(active_models_dir, fname)
                    tmp_dst = f"{dst}.promote.tmp"
                    shutil.copy2(src, tmp_dst)
                    os.replace(tmp_dst, dst)

            data_hash = compute_file_sha256(os.path.join(gold_dir, "gold_movies_features.parquet"))
            entry = register_current_models(models_dir=active_models_dir, data_hash=data_hash, activate=True)

            # Optional hot-reload signal to Serving API
            reloaded = False
            if reload_url:
                headers = {"Content-Type": "application/json"}
                if admin_token:
                    headers["X-Admin-Token"] = admin_token
                req = urllib.request.Request(reload_url, data=b"{}", headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=30) as resp:
                    if resp.status == 200:
                        reloaded = True

            status_payload.update({
                "status": "SUCCESS",
                "last_success_at": _utc_now(),
                "promoted_version": entry["version_id"],
                "data_hash": data_hash,
                "hot_reloaded": reloaded,
                "duration_seconds": round(time.perf_counter() - t0, 2),
            })
            _write_status(active_models_dir, status_payload)
            print("REFRESH PIPELINE SUCCEEDED:", json.dumps(status_payload, indent=2))
            return status_payload

    except PipelineLockBusyError as lock_exc:
        print(f"[REFRESH LOCK BUSY] {lock_exc}", file=sys.stderr)
        sys.exit(2)
    except Exception as exc:
        status_payload["error"] = str(exc)
        status_payload["duration_seconds"] = round(time.perf_counter() - t0, 2)
        _write_status(active_models_dir, status_payload)
        print(f"[REFRESH ALERT] Pipeline failed: {exc}", file=sys.stderr)
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="Live Data Refresh & Model Promotion Pipeline.")
    parser.add_argument("--engine", default="duckdb", choices=["pandas", "duckdb"])
    parser.add_argument("--crawl-target", type=int, default=0, help="Optional incremental crawl movie count (0 = skip crawl).")
    parser.add_argument("--reload-url", default="", help="Optional Serving API hot-reload URL (e.g. http://127.0.0.1:5000/api/admin/reload).")
    parser.add_argument("--admin-token", default=os.getenv("ADMIN_RELOAD_TOKEN", "") or os.getenv("ADMIN_API_TOKEN", ""))
    parser.add_argument("--sandbox-dir", default="", help="Optional isolated sandbox root.")
    args = parser.parse_args()
    run_refresh(
        engine=args.engine,
        crawl_target=args.crawl_target,
        reload_url=args.reload_url,
        admin_token=args.admin_token,
        sandbox_dir=args.sandbox_dir,
    )


if __name__ == "__main__":
    main()
