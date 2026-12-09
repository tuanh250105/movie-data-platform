# Data Ingestion Layer Rules (`src/ingestion/AGENTS.md`)

When modifying files in `src/ingestion/`:
1. **Rate Limiting & Resilience**: Always respect TMDb API rate limits in `tmdb_client.py` with exponential backoff and timeout guards. Never make unbounded synchronous API calls without retry handling.
2. **On-Demand Dual-Path Contract (`on_demand_ingest.py`)**:
   - **Fast-Path**: Immediately parses TMDb movie details, credits, and keywords in memory to serve real-time search/recommendation requests when a cache miss occurs.
   - **Slow-Path**: Appends newly fetched records to `data/raw/` safely without corrupting existing CSV/Parquet schemas or introducing duplicate `id` rows.
3. **Bronze Audit (`validate_bronze.py`)**: Any change to ingestion schemas or row counts must be validated by running `python src/ingestion/validate_bronze.py` so `data/raw/bronze_manifest.json` stays accurate.
