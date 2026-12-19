# Lakehouse Pipeline Rules (`src/pipeline/AGENTS.md`)

When modifying files in `src/pipeline/`:
1. **Idempotency & Deduplication**: `transform_silver.py` and `build_gold.py` must be 100% idempotent. Re-running them on the same Bronze input must produce identical row counts with `0` duplicate primary keys (`id` for movies, `review_id` for reviews).
2. **JSON Flattening Safety**: Malformed or missing JSON strings in `genres`, `cast`, `crew`, `keywords`, `production_companies`, or `production_countries` must gracefully fallback to empty strings `""` rather than raising runtime exceptions or producing `NaN`/`None` tokens.
3. **Metadata Soup Contract (`build_gold.py`)**:
   - `metadata_soup` in `gold_movies_features.parquet` must have **0% null/empty values**.
   - Preserve intentional feature weighting (e.g., repeating director/genres/cast tokens relative to overview text) unless conducting a documented ablation study.
4. **Validation**: Always run `python src/pipeline/validate_silver.py` after Silver changes and `python src/models/validate_gold.py` after Gold changes.
