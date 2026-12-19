# Serving & MLOps Tier Rules (`src/serving/AGENTS.md`)

When modifying files in `src/serving/`:
1. **Startup Warmup**: Keep inference engine warmup (`sentiment_pipeline.predict_proba` and `recommender.recommend`) at module initialization so the first user request never suffers cold-start latency.
2. **Fast-Path Rate Limiting**: Enforce `FAST_PATH_RATE_LIMIT_PER_MINUTE` before invoking `fetch_and_cache_movie_on_demand` on cache misses to protect TMDb API quotas.
3. **API Response Schema**: Maintain backward-compatible JSON response structures for:
   - `GET /api/health`
   - `GET /api/search?q=<query>`
   - `GET /api/recommend/<int:movie_id>`
   - `POST /api/sentiment`
4. **Container Readiness**: Any new Python dependency imported in `src/serving/` must be added to `requirements-serving.txt` (and `requirements.txt`) and verified against `Dockerfile`.
5. **Operational Runbook (Slow-Path & Concurrency)**:
   - **Never run the batch Bronze $\rightarrow$ Silver $\rightarrow$ Gold pipeline while the Serving API is actively writing to `data/raw/` via Slow-Path.**
   - **Restart the Serving API container/process** after restoring or modifying Bronze/Gold data, because `_known_ids` and the TF-IDF matrix live in RAM.
   - A single shared `requests.Session` in `tmdb_client.py` is acceptable under Gunicorn's `--workers 1 --threads 4` and the `10 calls/min` Fast-Path rate limit.
