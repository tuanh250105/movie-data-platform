"""
Delta Lake ACID MERGE (Upsert) & Time Travel Helper for Bronze On-Demand Ingestion.
Uses the pure Rust-backed `deltalake` Python package (no JVM / Spark required).
"""

import os
from typing import Dict, List
import pandas as pd
import pyarrow as pa
from deltalake import DeltaTable, write_deltalake


TABLE_PK = {
    "movies_metadata": "id",
    "credits": "id",
    "keywords": "id",
    "reviews": "review_id",
}


def merge_bronze_rows_to_delta(delta_root: str, rows_dict: Dict[str, List[Dict]]) -> Dict[str, int]:
    """
    Idempotently upserts Bronze rows into Delta Lake tables using MERGE on primary key.
    Note: Synthetic legacy tables (`links`, `ratings`) are intentionally excluded from
    the Delta Lake main flow (only the 4 active analytical tables are upserted).
    Returns mapping of table_name -> current Delta table version after commit.
    """
    os.makedirs(delta_root, exist_ok=True)
    versions: Dict[str, int] = {}

    for tbl_name, pk_col in TABLE_PK.items():
        row_list = rows_dict.get(tbl_name) or []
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
