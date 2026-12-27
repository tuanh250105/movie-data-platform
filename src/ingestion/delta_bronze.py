"""
Delta Lake ACID MERGE (Upsert) & Time Travel Helper for Bronze On-Demand Ingestion.
Uses the pure Rust-backed `deltalake` Python package (no JVM / Spark required).
Includes cross-media_type collision guard so movie IDs and TV IDs never overwrite each other.
"""

import json
import os
from datetime import datetime, timezone
from typing import Dict, List, Optional
import pandas as pd
import pyarrow as pa
from deltalake import DeltaTable, write_deltalake


TABLE_PK = {
    "movies_metadata": "id",
    "credits": "id",
    "keywords": "id",
    "reviews": "review_id",
}


def merge_bronze_rows_to_delta(
    delta_root: str,
    rows_dict: Dict[str, List[Dict]],
    conflict_log_path: Optional[str] = None,
) -> Dict[str, int]:
    """
    Idempotently upserts Bronze rows into Delta Lake tables using MERGE on primary key.
    Guard: if an incoming `movies_metadata` row has an `id` that already exists with a
    DIFFERENT `media_type`, that ID is NOT overwritten across any Bronze table and is
    recorded in the conflict log + printed as a warning.
    Returns mapping of table_name -> current Delta table version after commit.
    """
    os.makedirs(delta_root, exist_ok=True)
    versions: Dict[str, int] = {}
    blocked_ids = set()

    # Cross-media_type overwrite guard on movies_metadata
    mm_rows = rows_dict.get("movies_metadata") or []
    mm_path = os.path.join(delta_root, "movies_metadata")
    if mm_rows and os.path.exists(os.path.join(mm_path, "_delta_log")):
        dt_existing = DeltaTable(mm_path)
        existing_df = dt_existing.to_pandas(columns=["id", "media_type"]) if "media_type" in [f.name for f in dt_existing.schema().fields] else pd.DataFrame()
        if not existing_df.empty and "media_type" in existing_df.columns:
            existing_mt = dict(zip(existing_df["id"].astype(str), existing_df["media_type"].astype(str)))
            conflicts = []
            for row in mm_rows:
                rid = str(row.get("id", ""))
                inc_mt = str(row.get("media_type", "")).strip().lower()
                old_mt = existing_mt.get(rid, "").strip().lower()
                if rid and old_mt and inc_mt and old_mt != inc_mt:
                    blocked_ids.add(rid)
                    rec = {
                        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "id": rid,
                        "existing_media_type": old_mt,
                        "incoming_media_type": inc_mt,
                        "incoming_title": str(row.get("title", "")),
                    }
                    conflicts.append(rec)
                    print(
                        f"[Delta Guard] Skipped cross-media_type overwrite for id={rid} "
                        f"(existing={old_mt}, incoming={inc_mt})."
                    )
            if conflicts:
                log_path = conflict_log_path or os.path.join(delta_root, "media_type_conflicts.jsonl")
                os.makedirs(os.path.dirname(log_path), exist_ok=True)
                with open(log_path, "a", encoding="utf-8") as cf:
                    for rec in conflicts:
                        cf.write(json.dumps(rec, ensure_ascii=False) + "\n")

    for tbl_name, pk_col in TABLE_PK.items():
        row_list = rows_dict.get(tbl_name) or []
        if not row_list:
            continue
        if blocked_ids:
            id_key = "movieId" if tbl_name == "reviews" else "id"
            row_list = [r for r in row_list if str(r.get(id_key, "")) not in blocked_ids]
            if not row_list:
                continue

        df_src = pd.DataFrame(row_list).astype(str)
        df_src = df_src.drop_duplicates(subset=[pk_col], keep="first")
        src_arrow = pa.Table.from_pandas(df_src, preserve_index=False)
        tbl_path = os.path.join(delta_root, tbl_name)

        if not os.path.exists(os.path.join(tbl_path, "_delta_log")):
            write_deltalake(tbl_path, src_arrow, mode="overwrite")
            versions[tbl_name] = DeltaTable(tbl_path).version()
        else:
            dt = DeltaTable(tbl_path)
            (
                dt.merge(
                    source=src_arrow,
                    predicate=f"target.{pk_col} = source.{pk_col}",
                    source_alias="source",
                    target_alias="target",
                )
                .when_matched_update_all()
                .when_not_matched_insert_all()
                .execute()
            )
            versions[tbl_name] = DeltaTable(tbl_path).version()

    return versions


def read_delta_version(table_path: str, version: int = None) -> pd.DataFrame:
    """Reads a Delta Lake table at a specific historical version (Time Travel) or latest."""
    dt = DeltaTable(table_path, version=version) if version is not None else DeltaTable(table_path)
    return dt.to_pandas()
