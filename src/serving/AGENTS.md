# Serving & MLOps Tier Rules (`src/serving/AGENTS.md`)

When modifying files in `src/serving/`:
1. **Startup Warmup**: Keep inference engine warmup (`sentiment_pipeline.predict_proba` and `recommender.recommend`) at module initialization so the first user request never suffers cold-start latency.
2. **Fast-Path Rate Limiting**: Enforce `FAST_PATH_RATE_LIMIT_PER_MINUTE` before invoking `fetch_and_cache_movie_on_demand` on cache misses to protect TMDb API quotas.
3. **API Response Schema**: Maintain backward-compatible JSON response structures for:
   - `GET /api/health`
   - `GET /api/search?q=<query>`
   - `GET /api/recommend/<int:movie_id>`
   - `POST /api/sentiment`
4. **Container Readiness**: Any new Python dependency imported in `src/serving/` must be added to `requirements.txt` and verified against `Dockerfile`.
