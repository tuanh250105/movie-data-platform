<div align="center">

# MOVIE AND TV SHOW DATA LAKEHOUSE PLATFORM
### *End-to-End Open-Source Data Engineering & AI Recommendation System*

[![Python](https://img.shields.io/badge/Python-3.14-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Scikit--Learn](https://img.shields.io/badge/Scikit--Learn-1.9.1-F7931E?style=for-the-badge&logo=scikit-learn&logoColor=white)](https://scikit-learn.org/)
[![Apache Parquet](https://img.shields.io/badge/Apache_Parquet-Snappy_Format-blue?style=for-the-badge&logo=apache&logoColor=white)](https://parquet.apache.org/)
[![Flask](https://img.shields.io/badge/Flask-Gunicorn_Serving_API-000000?style=for-the-badge&logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![Docker](https://img.shields.io/badge/Docker-python:3.14--slim-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://www.docker.com/)
[![License](https://img.shields.io/badge/License-MIT_(Code_Only)-green.svg?style=for-the-badge)](LICENSE)

---

**Tác giả thực hiện:** [Lê Trần Tuấn Anh](https://github.com/tuanh250105) (MSSV: 23133003)  
**Đề tài:** *Xây dựng Data Platform sử dụng mã nguồn mở phục vụ hệ thống gợi ý phim và phân tích cảm xúc*

</div>

---

## 1. Tổng quan dự án

**Movie and TV Show Data Lakehouse Platform** là hệ thống kỹ thuật dữ liệu và học máy hoàn chỉnh theo kiến trúc **Medallion Lakehouse (Bronze → Silver → Gold)** trên **23.373 tác phẩm (22.298 phim điện ảnh, 1.075 phim bộ TV)** thu thập từ TMDb REST API (hỗ trợ DuckDB + Delta Lake và Pandas), triển khai hai mô hình học máy thời gian thực qua REST API Flask/Gunicorn + SQLite ẩn danh đóng gói Docker kèm Caddy HTTPS, dịch vụ làm mới `refresher` và giao diện Web tĩnh CSP-nghiêm ngặt tại `/`.

---

## 2. Sơ đồ kiến trúc hệ thống

```mermaid
flowchart TD
    subgraph T1 ["1. INGESTION TIER (Tầng Thu thập Dữ liệu)"]
        TMDB["TMDb REST API"] --> Client["Ingestion Core (tmdb_client.py)"]
        Client --> Crawler["Multi-Stream Crawler (tmdb_crawler.py)<br/>4 Key Groups + 6 Core Streams"]
        Client --> OnDemand["On-Demand Fetcher (on_demand_ingest.py)"]
    end

    subgraph T2 ["2. MEDALLION LAKEHOUSE STORAGE (Pandas + PyArrow + Parquet Snappy)"]
        Bronze["BRONZE LAYER<br/>(6 bảng CSV + Parquet & bronze_manifest.json)"]
        Silver["SILVER LAYER<br/>(4 bảng Parquet sạch, 0 duplicates, unlabeled flags)"]
        Gold["GOLD LAYER<br/>(Feature Store 20 cột, Metadata Soup 0% null)"]
    end

    subgraph T3 ["3. MACHINE LEARNING & MODELS (Scikit-learn 1.9.1 + SciPy CSR + Dense float16)"]
        Recommender["Hybrid Content Recommender (M2)<br/>(25% BGE-small float16 + 75% Multi-Field CSR + Tone Filter)"]
        Sentiment["Sentiment Analysis Classifier (M1)<br/>(Negation-Scope NOT_ + Word 1-3 + Balanced LR)"]
    end

    subgraph T4 ["4. SERVING & DUAL-PATH CONSUMPTION (Docker + Gunicorn + Flask)"]
        API["Flask REST API + Gunicorn (1w × 4t)"]
        WebUI["Static Web UI (GET /)"]
        BI["Power BI Desktop (đọc Silver Parquet)"]
    end

    Crawler -->|"1. Ghi nối tiếp CSV + sync Parquet"| Bronze
    Bronze -->|"2. Làm sạch, khử trùng, gắn cờ unlabeled"| Silver
    Silver -->|"3. Hợp nhất Metadata Soup V2"| Gold
    Gold -->|"4. Huấn luyện TF-IDF CSR"| Recommender
    Silver -->|"5. Huấn luyện trên tập có nhãn sạch"| Sentiment

    Recommender -->|"6. Gợi ý 1,6 ms tính toán / 8,9 ms HTTP"| API
    Sentiment -->|"7. Dự đoán cảm xúc 5,7 ms HTTP"| API
    Silver -. "8. Kết nối phân tích BI" .-> BI

    API <--> WebUI
    WebUI -. "A1. Cache Miss (Tìm phim mới)" .-> OnDemand
    OnDemand -. "A2. Fast-Path (timeout 5s, retries 1)" .-> API
    OnDemand -->|"A3. Slow-Path: ghi nối tiếp 6 bảng"| Bronze
```

---

## 3. Thành phần kỹ thuật và công nghệ đang vận hành

| Tầng kiến trúc | Công nghệ đang chạy | Phạm vi kỹ thuật chi tiết |
| :--- | :--- | :--- |
| **Ingestion Layer** | Python 3.14, TMDb REST API, Requests | Thu thập đa nguồn gồm **4 nhóm phân loại chính** (19 Genres, 11 Keywords, 10 Regional Cinema, 3 Eras) và **6 luồng nền tảng** (Popular, All-Time Classics, Weekly Trending, Hidden Gems, Anime, TV Series); bộ lọc chất lượng thích ứng, Schema Guard (`bronze_schema.py`), đồng bộ CSV→Parquet (`bronze_sync.py`) và kiểm toán (`validate_bronze.py`). |
| **Storage & ETL Layer** | DuckDB 2.0.1, Delta Lake (`deltalake` 1.7.0), Pandas 3.0.5, PyArrow 25.0.1, Apache Parquet (Snappy) | Hỗ trợ song song `--engine duckdb` (SQL + bảng Delta ACID `MERGE` / Time Travel không cần JVM, 100% parity `MD5`) và `--engine pandas` dự phòng; khử trùng lặp 100% theo `id`/`review_id`; phẳng hóa JSON (`genres_clean`, `top_cast_clean`, `director_clean`, `writers_producers_clean`, `keywords_clean`); gắn nhãn `unlabeled` cho review thiếu điểm. *(Cấu hình PySpark/Iceberg cho cụm lớn lưu trữ tại `docs/future/spark_session.py`, không import vào luồng chính; xem hướng dẫn nối Power BI Desktop tại [docs/powerbi.md](docs/powerbi.md).)* |
| **Gold Feature Store** | Pandas, PyArrow Parquet | Hợp nhất `silver_movies`, `silver_credits`, `silver_keywords` thành `gold_movies_features.parquet` (20 cột, 0% null `metadata_soup` theo công thức V2). |
| **Machine Learning Tier** | Scikit-learn 1.9.1, SciPy CSR, NumPy (`float16`), Joblib | 1. **Recommender (M2 Hybrid)**: Kết hợp `25%` vector ngữ nghĩa dày đặc `bge-small-en-v1.5` (`recommender_dense_fp16.npy`, `17,12 MiB` `float16`, chỉ dùng `numpy` lúc phục vụ) + `75%` Multi-Field CSR (`24.534` đặc trưng có tiền tố thực thể `dir_`/`genre_`/`kw_`/`cast_`/`wr_`/`era_`) + lọc tương thích tông màu + Bayesian `m=50` & `log1p(vote_count)`, độ trễ `< 4 ms` (SLA `< 25 ms`).<br/>2. **Sentiment (M1)**: Gắn phạm vi phủ định `NOT_` (`text_features.py`) + TF-IDF n-gram `(1,3)` (`25.000` đặc trưng) + `LogisticRegression(class_weight='balanced', C=2.0)`, loại mẫu thiếu điểm khỏi tập huấn luyện, kiểm định chéo 5×3 (`evaluate_sentiment_cv.py`). |
| **Serving & MLOps** | Flask 3.1.3, Gunicorn 27.0.1, SQLite (`user_store.py`), Docker (`python:3.14-slim`), Caddy HTTPS | REST API đầy đủ (tìm kiếm, gợi ý nội dung & gợi ý cá nhân hóa lai `/api/recommend/personal`, phản hồi/watchlist ẩn danh, phân tích cảm xúc, hot-reload `/api/admin/reload`, `/api/health` mở rộng); giới hạn tốc độ theo IP, cờ `FAST_PATH_ALLOW_WRITE=false` mặc định cho bản công khai, Web UI di động tại `/` + trang quyền riêng tư `/privacy`, quản lý phiên bản & rollback (`model_registry.py`), sao lưu/khôi phục (`tools/backup_restore.py`) và triển khai HTTPS (`docker-compose.prod.yml`). |

*(Lưu ý về thư mục `.agents/` và các tệp `AGENTS.md`: đây là cấu hình quy trình phát triển có hỗ trợ tác tử AI theo vai trò — không phải hệ thống đa tác tử chạy lúc vận hành.)*

---

## 4. Quy mô dữ liệu và chỉ số kiểm toán (đồng bộ tự động từ `docs/facts.json`)

<!-- AUTO:BEGIN README_METRICS -->
- **Bronze Layer (`data/raw/bronze_manifest.json` — 133.258 bản ghi thô trên 6 bảng)**:
  - `movies_metadata`: 23.373 bản ghi (21 cột, 9.718,40 KB Parquet / 25.611,74 KB CSV).
  - `credits`: 23.373 bản ghi (3 cột, 29.692,80 KB Parquet / 101.692,30 KB CSV).
  - `keywords`: 23.373 bản ghi (2 cột, 2.517,40 KB Parquet / 8.144,18 KB CSV).
  - `links` & `ratings` *(dữ liệu giả lập tương thích lược đồ, không dùng ở Silver/Gold)*: cùng 23.373 bản ghi.
  - `reviews`: 16.393 bản ghi (6 cột, 15.387,08 KB Parquet / 24.006,99 KB CSV).
  - Tổng dung lượng Bronze: **56,63 MB** Parquet Snappy so với **156,78 MB** CSV (tiết kiệm **63,88%**).
- **Silver Layer (`data/silver/silver_manifest.json` — 86.512 bản ghi sạch trên 4 bảng)**:
  - `silver_movies` (23.373 dòng, 24 cột, 10.530,84 KB), `silver_credits` (7 cột, 33.674,65 KB), `silver_keywords` (3 cột, 3.804,10 KB).
  - `silver_reviews`: 16.393 dòng (8 cột, 15.396,21 KB), gồm **15.173** bài có điểm (11.557 dương ≈ 76,2% / 3.616 âm ≈ 23,8%) và **1.220** bài `unlabeled` (thiếu điểm người dùng từ TMDb).
  - Tổng dung lượng Silver: **61,92 MB** Parquet so với **166,42 MB** CSV (tiết kiệm **62,79%**).
- **Gold Layer & Machine Learning (`data/gold/gold_manifest.json`, `models/sentiment_metrics.json`)**:
  - `gold_movies_features.parquet`: **23.373** bộ phim × **21** cột (22.117,84 KB ≈ 21,60 MB Parquet / 43,06 MB CSV, tỷ lệ rỗng `metadata_soup`: **0,0%**).
  - **Content-Based Recommender**: TF-IDF 24.534 đặc trưng, ma trận thưa CSR `23.373 × 24.534` chiếm **10,02 MiB** (`data` 6,62 MiB + `indices` 3,31 MiB + `indptr` 0,089 MiB; cộng thêm `_tfidf_T` lúc phục vụ tổng ~**20,04 MiB**), tiết kiệm **99,77%** so với ma trận dày 4,27 GiB. Độ trễ đo trong container Docker (`localhost:5000`, 100 lần sau 5 warmup): tính toán Recommender **1,6 ms** (p95 **2,0 ms**), toàn HTTP `/api/recommend` **8,9 ms** (p95 **12,1 ms**); benchmark xen kẽ 200 lần giảm từ **30,9 ms → 3,0 ms** (nhanh gấp **10,3×**).
  - **Sentiment Classifier (Biến thể B — giữ 11 từ phủ định, bỏ nhãn không đáng tin khỏi train)**: lọc `word_count >= 10` còn **16.288** bài (`total_reviews` trong JSON); huấn luyện trên **11.763** mẫu sạch (bỏ 1.267 mẫu không đáng tin). Trên **tập test sạch (2.936 mẫu)**: Accuracy **86,27%**, Balanced Accuracy **82,25%**, Macro F1 **81,72%**, ROC-AUC **0,9178**, F1 lớp âm **72,60%**. Trên **tập test đầy đủ (3.258 mẫu)**: Macro F1 **80,00%**, ROC-AUC **0,9096**. Kiểm định chéo **5 fold × 3 lần lặp** trên tập sạch: Accuracy **0,8605 ± 0,0063**, Macro F1 **0,8146 ± 0,0082**, Balanced Accuracy **0,8208 ± 0,0088**, ROC-AUC **0,9138 ± 0,0067**.
  - **Độ trễ Serving API (trong container Docker, Gunicorn 1 worker × 4 threads)**: `/api/search` **12,3 ms** (p95 18,6 ms), `/api/sentiment` **5,7 ms** (p95 7,4 ms).
<!-- AUTO:END README_METRICS -->

### Nâng cấp Sản phẩm v2 (đồng bộ tự động từ `docs/facts.json`)

<!-- AUTO:BEGIN README_V2_HIGHLIGHTS -->
- **Nền tảng DuckDB + Delta Lake (`--engine duckdb`)**: Benchmark xen kẽ 5 lần cùng phiên (15.871 phim + 14.618 review): Pandas trung vị **8,61 s** (`5,77–11,56 s`), DuckDB không Delta **9,21 s** (`6,89–11,07 s`), DuckDB + Delta **12,69 s** (`7,70–14,35 s`); giữ **100% parity** (`MD5 metadata_soup = e021bec75356abe06a0aa74b942d6448`). Các khoảng min–max giữa Pandas và DuckDB không Delta chồng nhau nên **không phân biệt được tốc độ**, còn Delta có xu hướng chậm hơn. DuckDB/Delta được chọn vì **SQL (34/42 cột Silver = 81,0% SQL thuần; 8/42 cột = 19,0% UDF Python phẳng hóa JSON), ACID `MERGE` và Time Travel (không cần JVM)** — không vì nhanh hơn. `duckdb`/`deltalake` chỉ nằm trong `requirements.txt`, không đưa vào ảnh Docker phục vụ.
- **Đánh giá Ngoại tuyến MovieLens (`ml-latest-small`, 600 user, 60/20/20 theo thời gian)**: Khớp **4.985/9.724** phim (51,26%) và **82.166/100.836** lượt đánh giá (81,48%). Hai baseline phổ biến: `most_popular` (theo `vote_count` TMDb, NDCG@10 `0,0392`) và `most_popular_train_only` (đếm lượt đánh giá tập train, không rò rỉ, NDCG@10 `0,0729`, độ phủ `1,10%`). Mốc tham chiếu lọc cộng tác `item_knn_user_cf` đạt **0,0865** (gấp ~3× TF-IDF thuần `0,0294`, nhưng không khác bản lai không rò rỉ `0,0843` có ý nghĩa). Tách trọng số theo bài toán: `/api/recommend/<id>` giữ **`0,90 / 0,08 / 0,02`** (phim tương tự); `/api/recommend/personal` dùng **`0,50 / 0,25 / 0,25`** (TMDb Bayesian + `log1p(vote_count)`, đạt NDCG@10 `0,0709`, **tương đương** `most_popular_train_only` về độ chính xác, độ phủ `5,28%`, đa dạng `0,9332`, có ghi chú nguy cơ rò rỉ tích lũy — xem [docs/LIMITATIONS.md](docs/LIMITATIONS.md)).
- **Tài nguyên & Độ trễ Docker v2 (`movie-serving-api:v2`, 923MB, non-root `uid=1000`, đo ở phiên độc lập)**: RAM `docker stats` đạt **223.7MiB / 15.47GiB** lúc chờ và **252.5MiB / 15.47GiB** khi tải liên tục; đề xuất tối thiểu **512 MiB RAM / 1 vCPU**. Đo trong container ở phiên v2: Recommender tính toán **0,74 ms** (p95 1,21 ms), `/api/recommend` HTTP **3,96 ms** (p95 6,55 ms), `/api/search` **5,46 ms**, `/api/sentiment` **2,79 ms** *(lưu ý: hai điều kiện đo độc lập, không phải tăng tốc thuật toán so với v1)*.
<!-- AUTO:END README_V2_HIGHLIGHTS -->

---

## 5. Hướng dẫn cài đặt và chạy hệ thống

### 5.1. Chạy nhanh bằng Docker (khuyến nghị)
```bash
cp .env.example .env   # (Tùy chọn) điền TMDB_API_KEY nếu muốn bật Fast-Path tìm phim mới
docker compose up --build
```
- Mở trình duyệt tại **http://localhost:5000/** (Web UI tĩnh kèm tìm kiếm poster TMDb, gợi ý Top-10 và phân tích cảm xúc).
- Không có `.env` hệ thống vẫn khởi động bình thường: tìm kiếm cục bộ, gợi ý và sentiment hoạt động đầy đủ, còn Fast-Path tự chuyển sang `DISABLED`.
- **Lưu ý quyền thư mục trên Linux server**: Container chạy bằng user không phải root (`appuser`, `uid=1000`). Nếu mount `./data/raw:/app/data/raw` để dùng Slow-Path trên Linux, cần cấp quyền ghi cho `uid 1000` (ví dụ `chown -R 1000:1000 data/raw`).

### 5.2. Chạy môi trường phát triển cục bộ (Python venv)
```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python src/serving/app.py
```

### 5.3. Chạy lại toàn bộ Pipeline dữ liệu & Huấn luyện mô hình
Vì dữ liệu lớn trong `data/` không theo dõi trong git, hãy đặt dữ liệu Bronze vào `data/raw/` (hoặc tạo bộ mẫu ~500 phim bằng `python tools/create_sample_dataset.py` nếu đang có dữ liệu đầy đủ), sau đó chạy:
```bash
python run_pipeline.py                # Bronze validate -> Silver -> Gold -> Train -> Gold validate
python run_pipeline.py --skip-train   # Chỉ chạy chuỗi ETL & kiểm định (bỏ qua huấn luyện lại)
```
*(Tiện ích kiểm toán tùy chọn: `src/ingestion/audit_review_ratings.py` gọi trực tiếp TMDb `/review/{id}` để đối soát cờ `rating_is_null` lịch sử — chỉ chạy khi cần tái kiểm toán và có `TMDB_API_KEY`.)*

### 5.4. Chạy bộ kiểm thử tự động & kiểm tra đồng bộ tài liệu
```bash
python -m unittest discover -s tests -v
python .agents/skills/qa-thesis-auditor/scripts/audit_project_sync.py
```

### 5.5. Ví dụ gọi 4 REST API Endpoint (`curl`)
```bash
# 1. Health check & metadata mô hình
curl http://localhost:5000/api/health

# 2. Tìm kiếm phim (trả movieId, poster_path, recommendable)
curl "http://localhost:5000/api/search?q=batman&limit=5"

# 3. Gợi ý Top-10 theo movieId duy nhất (ví dụ 155 = The Dark Knight)
curl "http://localhost:5000/api/recommend/155?top_k=10&sort_by=final"

# 3b. Tra cứu lô tối đa 50 phim theo danh sách ID (dùng cho tab Xem sau)
curl "http://localhost:5000/api/movies?ids=155,567973"

# 4. Phân tích cảm xúc bài đánh giá (có confidence guard & cảnh báo < 10 từ)
curl -X POST http://localhost:5000/api/sentiment \
  -H "Content-Type: application/json" \
  -d "{\"review_text\": \"An absolute masterpiece with stunning visuals and brilliant acting.\"}"
```

### 5.6. Quy tắc vận hành bắt buộc
1. **Không chạy pipeline batch (`run_pipeline.py`) trong lúc Serving API đang ghi Slow-Path vào `data/raw/`** (tránh xung đột đọc/ghi CSV).
2. **Khởi động lại Serving API** sau khi khôi phục hoặc cập nhật dữ liệu Bronze/Gold/Models (vì tập `_known_ids` và ma trận TF-IDF được nạp cố định vào RAM lúc khởi động).

---

## 6. Hạn chế chính (tóm tắt)

Chi tiết phân tích định lượng và hướng phát triển xem tại Mục 2.3 của [docs/THIET_KE_KY_THUAT_KHOA_LUAN.md](docs/THIET_KE_KY_THUAT_KHOA_LUAN.md):
- **Ngữ nghĩa tuyến tính Sentiment (M1)**: Dù M1 (`Negation-Scope NOT_` + Word `(1,3)` + Balanced LR) nâng Clean Test lên `Macro F1 81,72%`, `ROC-AUC 0,9178` (`CV 5×3 Macro F1 0,8146 ± 0,0082`, `ROC-AUC 0,9138 ± 0,0067`) và tăng phủ định ngắn từ `7/20 → 13/20`, mô hình tuyến tính vẫn đạt `3/7` trên kịch bản mỉa mai/tương phản dài; thử nghiệm Zero-Shot Transformer ONNX INT8 (Pha M2) đạt `18/20` câu ngắn nhưng tụt mạnh trên review TMDb dài (`Macro F1 75,85%`, trễ `88,2 ms`) nên chưa triển khai khi chưa fine-tune có giám sát trên GPU.
- **Chất lượng dữ liệu & nhãn**: Nhãn cảm xúc suy từ ngưỡng `rating >= 6,0` (còn `1.220` review thiếu điểm `unlabeled`), chia train/test theo review chưa nhóm theo phim, `12,12%` tác phẩm (`2.833`) thiếu `keywords_clean`, `links.csv`/`ratings.csv` là dữ liệu giả lập không dùng ở Silver/Gold.
- **Gợi ý nội dung & cá nhân hóa lai (M2)**: Recommender M2 (`alpha=0,25` BGE-small + Multi-Field CSR + lọc tông màu) đã khắc phục mù tông màu (*Interstellar* → *The Martian*, *Dune*; *Inception* → *Interstellar*, *Tenet*) và loại bỏ bão hòa `popularity/100` bằng `log1p(vote_count)`; trên mốc lịch sử v2.0 MovieLens (`15.871` tác phẩm), `/api/recommend/personal` đạt `NDCG@10 = 0,0709` (tương đương `most_popular_train_only` `0,0729`, độ phủ `5,28%` vs `1,10%`), còn trên mốc `23.373` tác phẩm (độ phủ MovieLens tăng lên `57,35%`), M2 nâng `Personal NDCG@10` lên `0,0803` (`HR@10 = 0,3851`). Chưa triển khai lọc cộng tác trên dữ liệu người dùng thật; phim mới từ Fast-Path trả `NOT_IN_MODEL_YET` cho đến lần chạy `refresh_pipeline.py` + hot reload kế tiếp.
- **Hạ tầng cục bộ**: `docs/future/spark_session.py` chỉ là cấu hình tham khảo cho cụm lớn, không import vào luồng chính.
- **Tài liệu chuyên sâu v2**:
  - [docs/LIMITATIONS.md](docs/LIMITATIONS.md) — Danh sách đầy đủ hạn chế định lượng (phủ định 7/20, định nghĩa đếm trùng tựa đề 520/1.105, MovieLens intersection bias, chưa dùng lọc cộng tác).
  - [docs/DEPLOY.md](docs/DEPLOY.md) — Hướng dẫn triển khai Production (`docker-compose.prod.yml` + Caddy HTTPS), đo RAM/CPU `docker stats` và sao lưu/khôi phục.
  - [docs/PRIVACY.md](docs/PRIVACY.md) — Chính sách quyền riêng tư dùng định danh giả danh (pseudonymous) qua cookie `ml_uid` và `DELETE /api/user/me`, giấy phép TMDb & MovieLens.
  - [docs/powerbi.md](docs/powerbi.md) — Hướng dẫn kết nối Power BI Desktop vào tầng Silver Parquet.
  - [docs/movielens_license_and_eval.md](docs/movielens_license_and_eval.md) & [docs/delta_time_travel_demo.md](docs/delta_time_travel_demo.md).

---

## 7. Cấu trúc thư mục repository

```text
.
├── .dockerignore                       # Chặn data/, tests/, docs/, .env khỏi Docker build context
├── .env.example                        # Mẫu biến môi trường (TMDB_API_KEY, API_HOST, API_PORT)
├── .gitignore                          # Chặn commit data/, .env, models_backup_t3/
├── AGENTS.md                           # Quy ước quản trị quy trình phát triển theo vai trò
├── Dockerfile                          # Image python:3.14-slim, non-root appuser (uid 1000), Gunicorn
├── LICENSE                             # Giấy phép MIT (áp dụng cho mã nguồn)
├── README.md                           # Tài liệu tổng quan dự án (có khối AUTO đồng bộ từ facts.json)
├── docker-compose.yml                  # Triển khai container API + mount ./data/raw + env_file optional
├── requirements.txt                    # Đầy đủ thư viện môi trường phát triển (Python 3.14)
├── requirements-serving.txt            # Thư viện tối giản cho Docker Serving (kèm gunicorn==27.0.1)
├── run_pipeline.py                     # Bộ điều phối chuỗi Bronze -> Silver -> Gold -> Train -> Validate
├── docs/
│   ├── facts.json                      # Nguồn số liệu duy nhất sinh từ 4 manifest & benchmarks
│   ├── build_facts.py                  # Script tổng hợp docs/facts.json
│   ├── sync_docs.py                    # Script đồng bộ khối AUTO vào README.md và THIET_KE
│   ├── generate_report.py              # Script sinh đồng nhất BAO_CAO_TIEN_DO (.docx & .md) từ facts.json
│   ├── THIET_KE_KY_THUAT_KHOA_LUAN.md  # Thiết kế kỹ thuật & kết quả thực nghiệm chi tiết
│   └── BAO_CAO_TIEN_DO_DATA_PLATFORM.{md,docx}
├── models/                             # 4 artifact production (scikit-learn 1.9.1)
│   ├── recommender_tfidf.joblib
│   ├── recommender_index.joblib
│   ├── sentiment_pipeline.joblib
│   └── sentiment_metrics.json
├── src/
│   ├── __init__.py
│   ├── ingestion/                      # tmdb_client, tmdb_crawler, bronze_schema, bronze_sync, on_demand_ingest, validate_bronze, audit_review_ratings
│   ├── pipeline/                       # __init__, transform_silver, validate_silver, build_gold, spark_session
│   ├── models/                         # __init__, train_recommendation, train_sentiment, evaluate_sentiment_cv, validate_gold
│   └── serving/                        # __init__, app.py, static/index.html
├── tests/                              # Tổng cộng 51 unit tests (chạy bằng python -m unittest discover -s tests -v)
│   ├── test_api.py                     # 11 test Flask test_client (mock TMDb, 0 ghi data/)
│   ├── test_bronze_schema.py           # 4 test Bronze->Silver->Sentiment sandbox E2E
│   ├── test_duckdb_delta.py            # 6 test DuckDB/Delta parity, Time Travel & cross-media_type guards
│   ├── test_ui_and_csp.py              # 16 test Web UI tĩnh, CSP/HSTS/X-Frame-Options, /api/movies, E1/E3/E4/E9
│   ├── test_v2_features.py             # 14 test user_store, personal hybrid, media_type filter, because_you_liked, CSRF, rate limit, lock, backup/restore
│   ├── negation_suite_20.json          # Bộ 20 câu phủ định đơn giản
│   ├── sentiment_scenarios.json        # 7 kịch bản cảm xúc mốc
│   └── baselines/                      # Các file mốc JSON (CV 5x3, độ trễ, split IDs, parity, MovieLens)
└── tools/
    ├── benchmark_api.py                # Script đo độ trễ HTTP 100 lần sau 5 warmup
    └── create_sample_dataset.py        # Script tạo bộ dữ liệu mẫu ~500 phim giữ parity 6 bảng
```

---

## 8. Giấy phép và ghi nguồn dữ liệu

- **Mã nguồn**: Phát hành theo giấy phép **MIT License** (xem [LICENSE](LICENSE)). Giấy phép MIT **chỉ áp dụng cho mã nguồn** của dự án, không áp dụng cho dữ liệu và hình ảnh poster.
- **Ghi nguồn TMDb**: *This product uses the TMDB API but is not endorsed or certified by TMDB.* Toàn bộ siêu dữ liệu phim, bài đánh giá và hình ảnh poster thuộc quyền sở hữu của The Movie Database (TMDb) và chịu sự điều chỉnh của điều khoản sử dụng API TMDb.
