# Machine Learning Tier Rules (`src/models/AGENTS.md`)

When modifying files in `src/models/`:
1. **Recommender System (`train_recommendation.py`)**:
   - Keep `tfidf_matrix` in `scipy.sparse.csr_matrix` format (`float32` / compact CSR) to guarantee memory footprint `< 15 MB` and single-query inference latency `< 25 ms`.
   - Never materialize the full dense $N \times N$ similarity matrix ($15,871 \times 15,871$) in memory or on disk. Compute cosine similarity on-the-fly via `linear_kernel(tfidf_matrix[idx], tfidf_matrix)`.
2. **Sentiment Classifier (`train_sentiment.py`)**:
   - Maintain strict stratified train-test splitting (`test_size=0.2`, `random_state=42`) to prevent data leakage.
   - Always use `class_weight="balanced"` (or explicit class-imbalance mitigation) and report `accuracy`, `balanced_accuracy`, `macro_f1`, `weighted_f1`, `roc_auc`, per-class precision/recall/F1, and confusion matrix to `models/sentiment_metrics.json`.
3. **Artifact Compatibility**: Model artifacts saved via `joblib.dump` (`recommender_tfidf.joblib`, `recommender_index.joblib`, `sentiment_pipeline.joblib`) must remain compatible with `src/serving/app.py`.
