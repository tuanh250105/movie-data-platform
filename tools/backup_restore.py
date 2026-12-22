"""
Backup and Restore Utility for SQLite User Store and Model Artifacts.

Usage:
    # Create timestamped tar.gz backup
    python tools/backup_restore.py --backup --out-dir backups/ --db data/user/users.db --models models/

    # Restore backup archive into a target directory
    python tools/backup_restore.py --restore backups/backup_20261219T080000Z.tar.gz --target-dir /tmp/restored
"""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
import time
import sys
from typing import Dict

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PIPELINE_SRC = os.path.join(PROJECT_ROOT, "src", "pipeline")
if PIPELINE_SRC not in sys.path:
    sys.path.insert(0, PIPELINE_SRC)
from pipeline_lock import acquire_pipeline_lock


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def create_backup(out_dir: str, db_path: str, models_dir: str) -> str:
    """Safely backs up SQLite DB (using sqlite3 online backup API) + model artifacts to tar.gz."""
    os.makedirs(out_dir, exist_ok=True)
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    archive_path = os.path.join(out_dir, f"lakehouse_backup_{ts}.tar.gz")
    manifest: Dict[str, object] = {"created_at": ts, "files": {}}

    with tempfile.TemporaryDirectory() as stage:
        # 1. Online SQLite backup (safe even if DB is open)
        if db_path and os.path.exists(db_path):
            db_stage = os.path.join(stage, "users.db")
            src_conn = sqlite3.connect(db_path)
            dst_conn = sqlite3.connect(db_stage)
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()
            manifest["files"]["users.db"] = {
                "size_bytes": os.path.getsize(db_stage),
                "sha256": _sha256(db_stage),
            }

        # 2. Model artifacts
        models_stage = os.path.join(stage, "models")
        os.makedirs(models_stage, exist_ok=True)
        if models_dir and os.path.isdir(models_dir):
            for fname in sorted(os.listdir(models_dir)):
                fpath = os.path.join(models_dir, fname)
                if os.path.isfile(fpath):
                    dst = os.path.join(models_stage, fname)
                    shutil.copy2(fpath, dst)
                    manifest["files"][f"models/{fname}"] = {
                        "size_bytes": os.path.getsize(dst),
                        "sha256": _sha256(dst),
                    }

        manifest_path = os.path.join(stage, "backup_manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)

        with tarfile.open(archive_path, "w:gz") as tar:
            for root, _, files in os.walk(stage):
                for fname in sorted(files):
                    full = os.path.join(root, fname)
                    arcname = os.path.relpath(full, stage).replace("\\", "/")
                    tar.add(full, arcname=arcname)

    return archive_path


def restore_backup(archive_path: str, target_dir: str) -> Dict[str, object]:
    """Restores a backup archive into target_dir and verifies SHA-256 checksums."""
    if not os.path.exists(archive_path):
        raise FileNotFoundError(f"Backup archive not found: {archive_path}")
    os.makedirs(target_dir, exist_ok=True)
    lock_path = os.path.join(os.path.abspath(target_dir), ".restore.lock")

    with acquire_pipeline_lock(lock_path, owner="backup_restore"):
        with tarfile.open(archive_path, "r:gz") as tar:
            # Prevent path traversal
            for member in tar.getmembers():
                norm = os.path.normpath(member.name)
                if norm.startswith("..") or os.path.isabs(norm):
                    raise ValueError(f"Unsafe archive member path: {member.name}")
            tar.extractall(path=target_dir, filter="data")

        manifest_path = os.path.join(target_dir, "backup_manifest.json")
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        verified = 0
        for rel_path, meta in manifest.get("files", {}).items():
            restored = os.path.join(target_dir, rel_path)
            if not os.path.exists(restored):
                raise FileNotFoundError(f"Missing restored file: {rel_path}")
            actual_sha = _sha256(restored)
            if actual_sha != meta["sha256"]:
                raise ValueError(f"Checksum mismatch for {rel_path}: expected {meta['sha256']}, got {actual_sha}")
            verified += 1

    return {"restored_to": target_dir, "verified_files": verified, "created_at": manifest.get("created_at")}


def main():
    parser = argparse.ArgumentParser(description="Backup and restore SQLite user store and model artifacts.")
    parser.add_argument("--backup", action="store_true", help="Create a backup archive.")
    parser.add_argument("--restore", type=str, default=None, help="Path to backup .tar.gz to restore.")
    parser.add_argument("--out-dir", default="backups")
    parser.add_argument("--db", default=os.path.join("data", "user", "users.db"))
    parser.add_argument("--models", default="models")
    parser.add_argument("--target-dir", default=None)
    args = parser.parse_args()

    if args.backup:
        out = create_backup(args.out_dir, args.db, args.models)
        print(json.dumps({"status": "OK", "archive": out, "size_bytes": os.path.getsize(out)}, indent=2))
    elif args.restore:
        if not args.target_dir:
            parser.error("--target-dir is required when using --restore")
        res = restore_backup(args.restore, args.target_dir)
        print(json.dumps({"status": "OK", **res}, indent=2))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
