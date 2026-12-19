"""
Model Registry & Rollback Manager (Pha 4).
Tracks versioned snapshots of production ML artifacts in models/versions/<version_id>/
along with metrics, data hash, and timestamps in models/registry.json.
Only activates a new model version after validate_gold.py passes all SLA guardrails.

Usage:
    python src/models/model_registry.py --list
    python src/models/model_registry.py --register --data-hash <sha256>
    python src/models/model_registry.py --rollback <version_id>
"""

import argparse
import hashlib
import json
import os
import shutil
import time
from typing import Optional

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MODELS_DIR = os.getenv("MODELS_DIR", os.path.join(PROJECT_ROOT, "models"))
REGISTRY_PATH = os.path.join(MODELS_DIR, "registry.json")
VERSIONS_DIR = os.path.join(MODELS_DIR, "versions")

ARTIFACT_FILES = [
    "recommender_tfidf.joblib",
    "recommender_index.joblib",
    "sentiment_pipeline.joblib",
    "sentiment_metrics.json",
]

SENTIMENT_SLA_FLOORS = {
    "accuracy": 0.83,
    "balanced_accuracy": 0.79,
    "macro_f1": 0.78,
    "roc_auc": 0.89,
}


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def compute_file_sha256(path: str) -> str:
    if not os.path.exists(path):
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_registry(models_dir: str = MODELS_DIR) -> dict:
    reg_p = os.path.join(models_dir, "registry.json")
    if os.path.exists(reg_p):
        with open(reg_p, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"active_version": "v1.0-thesis", "versions": []}


def save_registry(reg: dict, models_dir: str = MODELS_DIR) -> None:
    os.makedirs(models_dir, exist_ok=True)
    reg_p = os.path.join(models_dir, "registry.json")
    tmp = f"{reg_p}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(reg, f, indent=2, ensure_ascii=False)
    os.replace(tmp, reg_p)


def register_current_models(
    models_dir: str = MODELS_DIR,
    data_hash: str = "",
    version_id: Optional[str] = None,
    activate: bool = True,
    enforce_sla: bool = True,
) -> dict:
    """Snapshots current models/* into models/versions/<version_id>/ and updates registry.json.
    Rejects registration with ValueError if enforce_sla=True and any clean_test metric falls below SLA floors.
    """
    metrics_p = os.path.join(models_dir, "sentiment_metrics.json")
    if not os.path.exists(metrics_p):
        raise FileNotFoundError(f"Missing metrics file for registration: {metrics_p}")
    with open(metrics_p, "r", encoding="utf-8") as f:
        sent_m = json.load(f)
    clean_m = sent_m.get("clean_test") or sent_m

    if enforce_sla:
        violations = []
        for metric, floor in SENTIMENT_SLA_FLOORS.items():
            val = clean_m.get(metric)
            if val is None or float(val) < floor:
                violations.append(f"{metric}={val} < {floor}")
        if violations:
            raise ValueError(f"Model registration rejected by SLA gate: {', '.join(violations)}")

    ver_id = version_id or time.strftime("v%Y%m%dT%H%M%SZ", time.gmtime())
    ver_dir = os.path.join(models_dir, "versions", ver_id)
    os.makedirs(ver_dir, exist_ok=True)

    for fname in ARTIFACT_FILES:
        src = os.path.join(models_dir, fname)
        if not os.path.exists(src):
            raise FileNotFoundError(f"Missing artifact for registration: {src}")
        shutil.copy2(src, os.path.join(ver_dir, fname))

    entry = {
        "version_id": ver_id,
        "created_at": _utc_now(),
        "data_hash": data_hash,
        "variant_name": sent_m.get("variant_name", "variant_b"),
        "clean_test_metrics": {
            "accuracy": clean_m.get("accuracy"),
            "balanced_accuracy": clean_m.get("balanced_accuracy"),
            "macro_f1": clean_m.get("macro_f1"),
            "roc_auc": clean_m.get("roc_auc"),
        },
    }

    reg = load_registry(models_dir)
    reg["versions"] = [v for v in reg.get("versions", []) if v.get("version_id") != ver_id]
    reg["versions"].append(entry)
    if activate:
        reg["active_version"] = ver_id
    save_registry(reg, models_dir)
    return entry


def rollback_to_version(version_id: str, models_dir: str = MODELS_DIR) -> dict:
    """Restores artifacts from models/versions/<version_id>/ into active models/ atomically."""
    ver_dir = os.path.join(models_dir, "versions", version_id)
    if not os.path.isdir(ver_dir):
        raise FileNotFoundError(f"Model version not found: {ver_dir}")

    for fname in ARTIFACT_FILES:
        src = os.path.join(ver_dir, fname)
        if not os.path.exists(src):
            raise FileNotFoundError(f"Incomplete version snapshot '{version_id}': missing {fname}")
        dst = os.path.join(models_dir, fname)
        tmp = f"{dst}.rollback.tmp"
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)

    reg = load_registry(models_dir)
    reg["active_version"] = version_id
    reg["last_rollback_at"] = _utc_now()
    save_registry(reg, models_dir)
    return reg


def main():
    parser = argparse.ArgumentParser(description="Model Registry & Rollback CLI.")
    parser.add_argument("--list", action="store_true", help="List registered model versions.")
    parser.add_argument("--register", action="store_true", help="Snapshot and register active models/.")
    parser.add_argument("--version-id", type=str, default="", help="Optional explicit version ID.")
    parser.add_argument("--data-hash", type=str, default="", help="Optional SHA-256 hash of source data.")
    parser.add_argument("--rollback", type=str, default="", help="Rollback active models/ to a version ID.")
    args = parser.parse_args()

    if args.list:
        print(json.dumps(load_registry(), indent=2, ensure_ascii=False))
    elif args.register:
        entry = register_current_models(
            data_hash=args.data_hash,
            version_id=args.version_id or None,
        )
        print("Registered model version:", json.dumps(entry, indent=2))
    elif args.rollback:
        reg = rollback_to_version(args.rollback)
        print(f"Rolled back active model to: {reg['active_version']}")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
