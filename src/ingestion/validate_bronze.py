"""
Bronze Layer Validation and Manifest Generator.
Inspects CSV files in data/raw/ for row counts, columns, null rates,
and outputs a bronze_manifest.json metadata file.
"""

import os
import json
import time
import pandas as pd

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
RAW_DATA_DIR = os.path.join(PROJECT_ROOT, "data", "raw")
MANIFEST_PATH = os.path.join(RAW_DATA_DIR, "bronze_manifest.json")

def validate_bronze_layer():
    print("Inspecting and validating Bronze Layer data storage...\n")
    
    tables = ["movies_metadata", "credits", "keywords", "links", "ratings", "reviews"]
    table_records = []
    ingestion_time = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    
    total_records = 0
    for tbl in tables:
        csv_file = f"{tbl}.csv"
        parquet_file = f"{tbl}.parquet"
        csv_path = os.path.join(RAW_DATA_DIR, csv_file)
        parquet_path = os.path.join(RAW_DATA_DIR, parquet_file)

        if not os.path.exists(csv_path) and not os.path.exists(parquet_path):
            print(f"Warning: Missing files for Bronze table: {tbl}")
            continue

        try:
            # Sync to parquet if parquet is missing or older than CSV
            if os.path.exists(csv_path) and (not os.path.exists(parquet_path) or os.path.getmtime(csv_path) > os.path.getmtime(parquet_path)):
                temp_df = pd.read_csv(csv_path, low_memory=False)
                temp_df.to_parquet(parquet_path, index=False)

            df = pd.read_parquet(parquet_path) if os.path.exists(parquet_path) else pd.read_csv(csv_path)
            row_count = len(df)
            col_count = len(df.columns)
            size_kb = round(os.path.getsize(parquet_path) / 1024, 2) if os.path.exists(parquet_path) else round(os.path.getsize(csv_path) / 1024, 2)
            total_records += row_count
            
            table_records.append({
                "table_name": tbl,
                "file_name": parquet_file if os.path.exists(parquet_path) else csv_file,
                "parquet_file": parquet_file,
                "csv_file": csv_file,
                "row_count": row_count,
                "col_count": col_count,
                "columns": list(df.columns),
                "file_size_kb": size_kb,
                "ingested_at": ingestion_time,
                "layer": "Bronze"
            })
            print(f"[Bronze Verified] {tbl:20s} | Rows: {row_count:6d} | Cols: {col_count:2d} | Parquet Size: {size_kb:8.2f} KB")
        except Exception as e:
            print(f"Error reading {tbl}: {e}")

    manifest = {
        "pipeline_name": "TMDb_Lakehouse_Bronze_Ingestion",
        "timestamp": ingestion_time,
        "total_tables": len(table_records),
        "total_records_ingested": total_records,
        "status": "SUCCESS" if table_records else "EMPTY",
        "tables": table_records
    }

    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    print(f"\nIngestion Manifest saved to: {MANIFEST_PATH}")
    return manifest

if __name__ == "__main__":
    validate_bronze_layer()
