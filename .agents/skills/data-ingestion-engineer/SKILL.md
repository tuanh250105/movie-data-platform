---
name: data-ingestion-engineer
description: >-
  Use this skill when working on TMDb API crawling, on-demand Fast/Slow-Path ingestion,
  raw dataset deduplication, or auditing the Bronze layer (src/ingestion/ and data/raw/).
---

# Data Ingestion Engineer Runbook

You are acting as the **Data Ingestion Engineer** for the TLCN Movie Data Lakehouse Platform (`C:\Project\TLCN`).

## Scope & Key Files
- [`src/ingestion/tmdb_client.py`](file:///C:/Project/TLCN/src/ingestion/tmdb_client.py): HTTP session with retry, rate-limiting, and TMDb API authentication.
- [`src/ingestion/tmdb_crawler.py`](file:///C:/Project/TLCN/src/ingestion/tmdb_crawler.py): Multi-strategy batch crawler (Genres, Keywords, Regional, Eras, Streams) with 4-layer filtering and Fair-Share time budgeting.
- [`src/ingestion/on_demand_ingest.py`](file:///C:/Project/TLCN/src/ingestion/on_demand_ingest.py): Dual-path (Fast-Path in-memory + Slow-Path Bronze append) ingestion for cache-miss queries.
- [`src/ingestion/validate_bronze.py`](file:///C:/Project/TLCN/src/ingestion/validate_bronze.py): Audits all 6 Bronze tables (`movies_metadata`, `credits`, `keywords`, `links`, `ratings`, `reviews`) and writes [`data/raw/bronze_manifest.json`](file:///C:/Project/TLCN/data/raw/bronze_manifest.json).

## Standard Operating Procedures

### 1. Auditing Bronze Layer Integrity
Whenever raw files in `data/raw/` are modified or appended:
```powershell
cd C:\Project\TLCN
python src/ingestion/validate_bronze.py
```
Verify in `data/raw/bronze_manifest.json`:
- `status` is `"SUCCESS"`.
- Row counts across `movies_metadata`, `credits`, `keywords`, `links`, and `ratings` are 100% identical.
- Both `.csv` and `.parquet` files exist and are non-empty.

### 2. Testing On-Demand Ingestion (Fast/Slow Path)
To test on-demand fetching without corrupting production tables, verify that:
- `.env` contains a valid `TMDB_API_KEY`.
- `fetch_and_cache_movie_on_demand` deduplicates against existing IDs in `data/raw/movies_metadata.csv` before appending.
- Triggering a Slow-Path append is followed by a Silver/Gold rebuild or flagged for the `lakehouse-etl-engineer`.
