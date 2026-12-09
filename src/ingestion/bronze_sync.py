"""
Shared Bronze CSV -> Parquet synchronization helper.
Ensures fresh CSV appends (e.g. from Slow-Path on_demand_ingest.py or tmdb_crawler.py)
are atomically synced to Parquet before validation or Silver ETL reads.
"""

import os
from typing import List, Optional
import pandas as pd


def sync_bronze_parquet(bronze_dir: str, table_name: str) -> Optional[str]:
    """
    Synchronizes `{table_name}.csv` -> `{table_name}.parquet` in `bronze_dir` if CSV exists
    and Parquet is missing or older than CSV. Returns preferred readable file path, or None.
    """
    csv_path = os.path.join(bronze_dir, f"{table_name}.csv")
    parquet_path = os.path.join(bronze_dir, f"{table_name}.parquet")

    if not os.path.exists(csv_path) and not os.path.exists(parquet_path):
        return None

    if os.path.exists(csv_path) and (
        not os.path.exists(parquet_path)
        or os.path.getmtime(csv_path) > os.path.getmtime(parquet_path)
    ):
        temp_df = pd.read_csv(csv_path, low_memory=False)
        tmp_path = f"{parquet_path}.tmp"
        try:
            temp_df.to_parquet(tmp_path, index=False)
            os.replace(tmp_path, parquet_path)
        except Exception:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise
        print(
            f"[Bronze Sync] Synced newer {table_name}.csv -> {table_name}.parquet ({len(temp_df)} rows)",
            flush=True,
        )

    return parquet_path if os.path.exists(parquet_path) else csv_path


def sync_and_load_bronze_table(
    bronze_dir: str, table_name: str, columns: Optional[List[str]] = None
) -> Optional[pd.DataFrame]:
    """
    Syncs Bronze CSV -> Parquet if needed and loads the table as a DataFrame.
    """
    path = sync_bronze_parquet(bronze_dir, table_name)
    if path is None:
        return None
    if path.endswith(".parquet"):
        return pd.read_parquet(path, columns=columns)
    return pd.read_csv(path, low_memory=False, usecols=columns)
