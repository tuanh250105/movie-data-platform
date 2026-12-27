# Changelog & Release Notes

Tất cả các thay đổi quan trọng của **Movie and TV Show Data Lakehouse Platform** được ghi lại tại đây.

---

## [v2.1 — Unreleased (nhánh `feature/model-upgrade`)] — 2026-12-27

### Mở rộng dữ liệu & Nâng cấp 2 mô hình ML (Pha M1 + M2)
- **Mở rộng kho dữ liệu TMDb (+47,27%)**: Tăng từ `15.871` lên **23.373 tác phẩm (22.298 phim điện ảnh, 1.075 phim bộ TV)** và **16.393 đánh giá** (`15.173` có điểm, `1.220` `unlabeled`), tổng `133.258` bản ghi Bronze (`160,54 MB` CSV → `57,99 MB` Parquet Snappy), giữ nguyên toàn vẹn 1:1 Bronze → Silver → Gold.
- **Recommender M2 (Hybrid Dense Semantic + Multi-Field CSR)**:
  - Nâng cấp `src/models/train_recommendation.py` & `src/serving/app.py`: kết hợp `25%` vector ngữ nghĩa `Xenova/bge-small-en-v1.5` (`models/recommender_dense_fp16.npy`, `17,12 MiB` `float16`, chỉ dùng `numpy` lúc phục vụ, 0 gói mới trong `requirements-serving.txt`) + `75%` Multi-Field CSR (`24.534` đặc trưng tiền tố thực thể `dir_`/`genre_`/`kw_`/`cast_`/`wr_`/`era_`, `10,02 MiB`) + bộ lọc tương thích tông màu + Bayesian `m=50` & `log1p(vote_count)`.
  - Độ trễ trung vị `1,73 ms`–`3,24 ms` (`p95 = 3,99 ms`, `< 25 ms` SLA); khắc phục dứt điểm lỗi lạc tông (*Inception* `#1 Interstellar`, `#5 Tenet`; *Interstellar* `#1 The Martian`, `#4 Dune`; *The Dark Knight* `#4 The Batman`; *Furie* `#1 Furies`, `#3 578: Magnum`, `#5 Clash`).
  - Trên MovieLens TV-free `@10` (`5.577/9.724 = 57,35%` phim khớp, loại `42` ID TV): `Personal NDCG@10` tăng `0,0769 → 0,0803`, `HR@10` tăng `0,3733 → 0,3851` (`Cov = 4,60%`).
- **Sentiment M1 (Negation-Scope + Balanced LR; giữ nguyên sau thực nghiệm M2)**:
  - Bổ sung `src/models/text_features.py` (gắn phạm vi phủ định `NOT_`) + TF-IDF n-gram `(1,3)` `25.000` đặc trưng + `LogisticRegression(class_weight='balanced', C=2.0)` (`476 KB`, `1,36 ms`).
  - Đạt **Accuracy 86,27%**, **Balanced Accuracy 82,25%**, **Macro F1 81,72%**, **ROC-AUC 0,9178** trên Clean Test (`2.936` mẫu); **CV 5×3**: `Macro F1 0,8146 ± 0,0082`, `ROC-AUC 0,9138 ± 0,0067`; `negation_suite_20` tăng gần gấp đôi (`7/20 → 13/20`).
  - Thí nghiệm Pha M2 với Zero-Shot Transformer ONNX INT8 (`distilbert-sst2-int8` và `twitter-roberta-int8`, lưu tại `tests/baselines/m2_sentiment_eval_23373.json`) bị lệch miền trên bài phê bình dài TMDb (`Macro F1` giảm xuống `75,85%` / `66,47%`, trễ `88–174 ms`) nên không triển khai; giữ M1 và ghi nhận hướng fine-tune có giám sát trên GPU.
- **Phân tích lỗi & Cải thiện tầng sản phẩm/dữ liệu**:
  - Xuất bảng phân tích lỗi định lượng [tests/baselines/error_analysis_23373.json](tests/baselines/error_analysis_23373.json): `59,85%` lỗi Sentiment M1 nằm ở biên điểm `5,0/6,0`; rào chắn `margin < 0,20` bắt `49,5%` tổng số lỗi (`41,44%` error rate ở nhóm cảnh báo vs `8,13%` ở nhóm tự tin).
  - Đưa cột `media_type` (`movie`/`tv`) từ Silver xuống Gold (`21` cột), `recommender_index.joblib`, API (`/api/search?media_type=...&genre=...`) và Web UI (nhãn *Phim* / *Phim bộ*, bộ lọc loại tác phẩm & thể loại, lời giải thích *"Vì bạn thích `<tên phim>`"* trên tab *Dành cho bạn*).
- **Kiểm thử & Đồng bộ**: **51 unit tests** PASS (`validate_gold.py` SUCCESS, `audit_project_sync.py --ci` 0 lỗi).

---

## [v2.0] — 2026-12-27

### Tính năng chính
- **Nền tảng dữ liệu DuckDB + Delta Lake (không JVM)**:
  - Bổ sung `src/pipeline/transform_silver_duckdb.py` (`--engine duckdb|pandas`, giữ 100% parity `15.871` phim / `14.618` review / `MD5 metadata_soup = e021bec75356abe06a0aa74b942d6448`, `34/42` cột Silver = `81,0%` SQL thuần, `8/42` cột = `19,0%` UDF Python phẳng hóa JSON).
  - Bổ sung `src/ingestion/delta_bronze.py` hỗ trợ ACID `MERGE` (idempotent upsert) và Time Travel cho tầng Bronze; lưu trữ `spark_session.py` sang `docs/future/spark_session.py`.
- **Lưu trữ người dùng ẩn danh & Gợi ý cá nhân hóa lai**:
  - `src/serving/user_store.py` (SQLite dùng định danh giả danh (pseudonymous) qua cookie, khởi tạo lười khi dùng lần đầu — không tạo tệp trong `data/` lúc import/test): cookie ẩn danh `ml_uid` (`HttpOnly`, `SameSite=Lax`, `Secure` qua HTTPS), endpoints `/api/user/state`, `/api/feedback`, `/api/watchlist`, `/api/impressions`, `DELETE /api/user/me` (xóa tầng toàn bộ 4 bảng), và trang quyền riêng tư `GET /privacy`.
  - Tách trọng số sản phẩm theo bài toán: `/api/recommend/<id>` giữ `0,90 / 0,08 / 0,02` (khớp 10/10 baseline v1.0); `/api/recommend/personal` dùng `0,50 / 0,25 / 0,25` (TMDb Bayesian `vote_average` `m=50` + `log1p(vote_count)`).
- **Làm mới dữ liệu, Quản lý phiên bản & Chống ghi chồng**:
  - `src/pipeline/refresh_pipeline.py` + `tools/run_refresh.sh`: cào phim mới → Bronze → Silver DuckDB → Gold → huấn luyện staging → rào chắn SLA (`validate_gold.py`) → promote nguyên tử → đăng ký phiên bản (`src/models/model_registry.py`, hỗ trợ `--rollback`) → hot reload không dừng dịch vụ (`POST /api/admin/reload`).
  - `src/pipeline/pipeline_lock.py`: khóa tệp OS không chặn (`fcntl.flock` / `msvcrt.locking`, tự nhả khi `kill -9`), chặn refresh chạy chồng (mã thoát `2`) và trả `HTTP 200 maintenance_locked` cho Fast-Path khi đang bảo trì.
- **Bảo mật, Triển khai & Kiểm thử**:
  - `docker-compose.prod.yml` + `Caddyfile`: chặn cứng `/api/admin/*` từ bên ngoài (`403 Forbidden`), `ProxyFix` tin cậy đúng 1 proxy (`TRUSTED_PROXY_COUNT=1`), so sánh token thời gian hằng (`hmac.compare_digest`), chống CSRF theo `Origin`/`Referer`, `FAST_PATH_ALLOW_WRITE=false` mặc định cho bản công khai, non-root `appuser` (`uid=1000`).
  - `/api/health` mở rộng: `model_version`, `data_timestamp`, `last_refresh_success_at`, `last_refresh_status`, `data_age_seconds`.
  - `tools/backup_restore.py` (SQLite Online Backup + SHA-256), GitHub Actions CI (`.github/workflows/ci.yml` — đã xác minh xanh trên remote GitHub Run `52093220217`: 50 unit tests, `audit_project_sync --ci`, `pip-audit`, `caddy validate`, Docker build non-root/không `.env`), bộ kiểm thử nâng từ 15 lên **50 unit tests** (đều đạt trên Windows và Linux `python:3.14-slim`).

### Kết quả đánh giá chính (trên MovieLens `ml-latest-small`, 600 user, 60/20/20 theo thời gian, bootstrap 1.000 lần, đã loại 20 ID phim bộ TV nhiễm)
- **Độ phủ khớp nối**: `4.985 / 9.724` phim (`51,26%`), `82.166 / 100.836` lượt đánh giá (`81,48%`).
- **Baseline phổ biến**:
  - `most_popular` (TMDb `vote_count`): `NDCG@10 = 0,0392 [0,0320; 0,0475]`, `HR@10 = 0,2400`, độ phủ `0,76%`.
  - `most_popular_train_only` (lượt đánh giá tập train, không rò rỉ; nguồn chuẩn `recsys_eval.json`): `NDCG@10 = 0,0729 [0,0628; 0,0838]`, `HR@10 = 0,3317 [0,2917; 0,3733]`, độ phủ `1,10%`, đa dạng `0,9688`.
- **Mô hình triển khai**:
  - `/api/recommend/<id>` (`0,90/0,08/0,02`, phim tương tự): `NDCG@10 = 0,0175 [0,0131; 0,0229]`, `HR@10 = 0,1117` trên bài toán *"phim kế tiếp"* (khác loại bài toán; trùng thể loại mô tả `88,22%`).
  - `/api/recommend/personal` (`0,50/0,25/0,25`, TMDb Bayesian + `log1p(vote_count)`): `NDCG@10 = 0,0709 [0,0613; 0,0816]`, `HR@10 = 0,3533 [0,3183; 0,3900]`, độ phủ `5,28%`, đa dạng `0,9332` — **tương đương** `most_popular_train_only` về độ chính xác (paired bootstrap `-0,0019 [-0,0138; 0,0091]`, KHÔNG vượt).
- **Mốc tham chiếu nghiên cứu (không triển khai)**:
  - `profile_hybrid_leak_free` (`0,60/0,20/0,20`, train-only): `NDCG@10 = 0,0843 [0,0734; 0,0948]`, độ phủ `3,95%`.
  - `item_knn_user_cf` (Lọc cộng tác train-only, `shrink=0, k=all`): `NDCG@10 = 0,0865 [0,0755; 0,0977]`, `HR@10 = 0,3967`, độ phủ `10,57%` (gấp ~3× TF-IDF thuần `0,0294`, không khác bản lai không rò rỉ có ý nghĩa: `+0,0022 [-0,0090; 0,0134]`).
- **Tài nguyên Docker (`movie-serving-api:v2`, `923 MB`)**: RAM `223,7 MiB` lúc chờ / `252,5 MiB` lúc tải (`docker stats`); đề xuất tối thiểu `512 MiB RAM / 1 vCPU`.
- **Benchmark Silver ETL (5 lần xen kẽ)**: Pandas trung vị `8,61 s` (`5,77–11,56 s`), DuckDB không Delta `9,21 s` (`6,89–11,07 s`) — không phân biệt được tốc độ; DuckDB + Delta `12,69 s` (`7,70–14,35 s`) có xu hướng chậm hơn.

### Hạn chế đã biết
- Sentiment Biến thể B (`Macro F1 = 80,40%`, `ROC-AUC = 0,9061` trên clean test) vẫn đạt `7/20` trên bộ câu phủ định ngắn và chưa xử lý tốt mỉa mai.
- `/api/recommend/personal` dùng `vote_count` tích lũy của TMDb (có nguy cơ rò rỉ thời gian ở đánh giá offline) và chỉ tương đương baseline phổ biến về độ chính xác; muốn vượt cần thêm Item-kNN huấn luyện từ phản hồi người dùng sản phẩm khi đủ dữ liệu (MovieLens chỉ để đánh giá).
- `.github/workflows/refresh.yml` chỉ là kiểm tra CLI mẫu vì `data/` không nằm trong git.
- Xem chi tiết đầy đủ tại [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

### Chưa kiểm chứng
- Chạy lịch `systemd timer` / `cron` thực tế trên máy chủ **VPS Linux thật** (mới kiểm chứng `tools/run_refresh.sh` trong container Linux `python:3.14-slim`).
- Chứng chỉ **HTTPS Let's Encrypt với tên miền công khai thật** và độ trễ người dùng qua mạng Internet (mới kiểm chứng Caddy HTTPS cục bộ với `localhost`).
- Phân tách **rate limit theo IP khách thật** trên VPS Linux (Docker Desktop che IP khách bằng cổng mạng `172.18.0.1`).

---

## [v1.0-thesis] — 2026-12-19
- Hoàn thiện 5 tầng Medallion Lakehouse (Bronze/Silver/Gold), Recommender TF-IDF CSR + `argpartition`, Sentiment Biến thể B + kiểm định chéo 5×3, Flask/Gunicorn Docker `python:3.14-slim`, đồng bộ tự động `docs/facts.json` và 15 unit tests.
