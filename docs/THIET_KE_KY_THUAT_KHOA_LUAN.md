# THIẾT KẾ KỸ THUẬT VÀ KẾT QUẢ THỰC NGHIỆM HỆ THỐNG DATA LAKEHOUSE & AI GỢI Ý ĐIỆN ẢNH

**Đề tài Khóa luận Tốt nghiệp:** Xây dựng Data Platform sử dụng mã nguồn mở phục vụ hệ thống gợi ý phim và phân tích cảm xúc  
**Sinh viên thực hiện:** Lê Trần Tuấn Anh (MSSV: 23133003)  
**Ngành:** Kỹ thuật Dữ liệu — Khoa Công nghệ Thông tin, Trường Đại học Sư phạm Kỹ thuật TP. Hồ Chí Minh  

---

## PHẦN I: THIẾT KẾ KIẾN TRÚC HỒ DỮ LIỆU MEDALLION VÀ DÒNG CHẢY DỮ LIỆU (DATA LINEAGE)

### 1.1. Tổng quan Kiến trúc Phân tầng Medallion Lakehouse

Hệ thống được thiết kế theo kiến trúc hồ dữ liệu hiện đại (Data Lakehouse) dựa trên nguyên lý Medallion Architecture gồm ba phân tầng kế thừa đơn hướng:
- **Tầng Bronze (Raw Layer)**: Lưu trữ trung thực dữ liệu gốc thu thập từ nguồn ngoài, hoạt động theo nguyên tắc ghi nối tiếp (Append-only) và kiểm soát cấu trúc (Schema Guard).
- **Tầng Silver (Cleaned & Standardized Layer)**: Dữ liệu được làm sạch, khử trùng lặp theo khóa chính, chuẩn hóa kiểu dữ liệu nguyên thủy, phẳng hóa các trường cấu trúc phức tạp (JSON), gắn nhãn `unlabeled` cho bài đánh giá thiếu điểm và nén thành các bảng Parquet Snappy.
- **Tầng Gold (Curated & Feature Store Layer)**: Dữ liệu được tổng hợp đa thuộc tính thành Feature Store phục vụ trực tiếp cho các mô hình học máy *(các bảng tổng hợp nghiệp vụ Aggregated Marts là hướng mở rộng cho giai đoạn tiếp theo)*.

### 1.2. Tầng Nạp Dữ liệu Thô (Bronze Ingestion Layer)

Module thu thập dữ liệu đặt tại `src/ingestion/tmdb_crawler.py` kết nối với TMDb REST API thông qua bộ điều hợp an toàn `src/ingestion/tmdb_client.py`:
1. **Cơ chế điều tiết lưu lượng và thử lại (`tmdb_client.py`)**: Thiết lập khoảng nghỉ `delay_sec = 0,08` giây giữa các request. Khi gặp mã trạng thái HTTP `429`, hệ thống đọc header `Retry-After` (mặc định 2 giây) để tạm dừng; khi gặp lỗi máy chủ `5xx` hoặc lỗi mạng, hệ thống lùi tuyến tính (`delay_sec × attempt`) theo tham số `retries` cấu hình được (mặc định `timeout=10s, retries=3` cho crawler; `timeout=5s, retries=1` cho Fast-Path); với mã lỗi `401` hoặc `404`, hệ thống không thử lại và trả về rỗng. Mọi thông điệp log đều đi qua `sanitize_log_message()` để thay `TMDB_API_KEY` bằng `***`.
2. **Kiến trúc thu thập đa nguồn (`--mode all`)**: Kết hợp **4 nhóm phân loại chính** và **6 luồng nền tảng**:
   - *4 nhóm phân loại chính*: 19 Movie Genres (`genres`), 11 Curated Thematic Keywords (`keywords`), 10 Regional & World Cinema (`regions` — Việt Nam, Hàn Quốc, Nhật Bản, Ấn Độ, Pháp, Tây Ban Nha, Trung Quốc, Đức, Ý, Thái Lan với ngưỡng `vote_count.gte` riêng ở bước truy vấn `/discover/movie`: 3 cho Việt Nam, 15 cho Nhật/Hàn/Ấn, 20 cho châu Âu), và 3 thời kỳ điện ảnh (`eras`: Classics 1970–1989, Modern 1990–2009, Contemporary 2010–2026).
   - *6 luồng nền tảng (`streams`)*: Popular Movies, All-Time Classics, Weekly Trending, Cult Classics & Hidden Gems, Dedicated Japanese Anime, và TV Series.
3. **Bộ lọc chất lượng thích ứng trong `process_movie_item()`**:
   - Phim tiếng Anh (`lang == "en"`): Loại bỏ nếu `runtime < 40` **và** `vote_count < 500` (tức giữ lại nếu thời lượng $\ge 40$ phút **hoặc** số lượt bình chọn $\ge 500$).
   - Phim phi tiếng Anh (`lang != "en"`): Loại bỏ nếu `runtime < 30` **và** `vote_count < 5` (tức giữ lại nếu thời lượng $\ge 30$ phút **hoặc** số lượt bình chọn $\ge 5$), kết hợp với ngưỡng `vote_min` theo vùng ở bước truy vấn `/discover/movie` nhằm bảo tồn điện ảnh khu vực.
4. **Cơ chế chống trùng lặp nối tiếp (Incremental Preloading)**: Khởi tạo bảng băm trong bộ nhớ (`seen_ids`) nạp toàn bộ mã định danh đã tồn tại trên đĩa, giúp kiểm tra trùng lặp với độ phức tạp $O(1)$.
5. **Kiểm soát cấu trúc bảng (Schema Guard — `bronze_schema.py`)**: Hàm `append_dict_to_csv` so khớp danh sách cột tiêu đề trước mỗi lượt ghi nối tiếp; đồng thời khi bài đánh giá từ TMDb không có `author_details.rating`, `build_bronze_rows()` ghi `rating = ""` và `sentiment = ""` (không gán mặc định `7.0`/`positive`).

<!-- AUTO:BEGIN THIET_KE_BRONZE_STATS -->
6. **Thống kê hồ dữ liệu Bronze**: Tổng cộng **133.258 bản ghi thô** được bảo toàn trên 6 bảng dữ liệu, đồng bộ song song ở hai định dạng Parquet Snappy và CSV với các số liệu chính xác trên đĩa (`data/raw/bronze_manifest.json`):
   - `movies_metadata`: 23.373 bản ghi, 21 cột (9.718,40 KB Parquet / 25.611,74 KB CSV).
   - `credits`: 23.373 bản ghi, 3 cột (29.692,80 KB Parquet / 101.692,30 KB CSV).
   - `keywords`: 23.373 bản ghi, 2 cột (2.517,40 KB Parquet / 8.144,18 KB CSV).
   - `links`: 23.373 bản ghi, 3 cột (469,12 KB Parquet / 498,87 KB CSV) *(dữ liệu giả lập tương thích lược đồ MovieLens)*.
   - `ratings`: 23.373 bản ghi, 4 cột (206,39 KB Parquet / 590,61 KB CSV) *(dữ liệu giả lập, không dùng ở Silver/Gold)*.
   - `reviews`: 16.393 bản ghi, 6 cột (15.387,08 KB Parquet / 24.006,99 KB CSV).
   - **Tổng dung lượng lưu trữ**: Parquet đạt **57.991,19 KB** (~56,63 MB); CSV đạt **160.544,69 KB** (~156,78 MB). Định dạng Parquet nén Snappy giúp tiết kiệm **63,88%** dung lượng đĩa so với CSV thuần.
<!-- AUTO:END THIET_KE_BRONZE_STATS -->

7. **Chiến lược Lưu trữ Song song CSV và Parquet (Dual-Storage Strategy)**:
   - **Vai trò định dạng CSV (Write-Optimized Storage)**: Phục vụ cơ chế ghi nối tiếp đơn hướng (Append-only) cho cả batch crawler và Slow-Path Micro-Ingestion mà không phải đọc toàn bộ bảng vào RAM.
   - **Vai trò định dạng Parquet (Read-Optimized Mirror)**: Tự động đồng bộ từ CSV sang Parquet nén Snappy qua `src/ingestion/bronze_sync.py` và `src/ingestion/validate_bronze.py`, lưu sẵn lược đồ dạng cột và tăng tốc đọc I/O cho tầng Silver.

### 1.3. Tầng Làm sạch và Chuẩn hóa (Silver Cleansing Layer)

Quy trình ETL tại `src/pipeline/transform_silver.py` chuyển đổi dữ liệu thô sang 4 bảng sạch (ghi nguyên tử qua `.tmp` + `os.replace`):
1. **Khử trùng lặp bản ghi**: Chuẩn hóa kiểu khóa chính `id` (Int64) và `review_id` trước khi `drop_duplicates()`, đạt tỷ lệ trùng lặp `0,0%` và đảm bảo toàn vẹn khóa ngoại `0` bài đánh giá mồ côi.
2. **Ép kiểu dữ liệu và xử lý ngắt dòng**: Ép `id` về `Int64`, các trường số thực (`budget`, `revenue`, `runtime`, `popularity`, `vote_average`, `rating`) về `float64`, và chuẩn hóa ngày phát hành `YYYY-MM-DD`. Loại bỏ ký tự ngắt dòng (`\r\n`, `\n`) trong chuỗi văn bản bằng Regex để tương thích an toàn với công cụ BI (Power BI Desktop).
3. **Phẳng hóa cấu trúc JSON (JSON Flattening)**: Bóc tách an toàn các mảng JSON lồng nhau thành chuỗi phân cách dấu phẩy: `genres_clean`, `top_cast_clean` (tối đa 10 diễn viên chính), `director_clean`, `writers_producers_clean`, `keywords_clean`, `production_companies_clean`, `production_countries_clean`.
4. **Làm sạch và gắn cờ nhãn bài đánh giá (`silver_reviews.parquet`)**: Silver lọc bỏ bài nhận xét có độ dài ký tự `<= 20` ký tự (bộ lọc `word_count >= 10` từ được thực hiện ở bước huấn luyện `src/models/train_sentiment.py`). Kết hợp đối chiếu tệp cờ `data/raw/reviews_rating_flags.csv`, các bài đánh giá thiếu điểm người dùng (`rating` rỗng/`NaN` hoặc `rating_is_null == True`) được gán `has_user_rating = False`, `rating = NaN`, `sentiment_label = "unlabeled"` (**1.074** bài); **13.544** bài có điểm thực được gán `positive` (`10.300`, ~`76,0%`) nếu `rating >= 6,0` và `negative` (`3.244`, ~`24,0%`) nếu `rating < 6,0`.
5. **Ghi chú kiến trúc thực thi (v2 — DuckDB + Delta Lake)**: Bên cạnh engine `pandas` dự phòng (`src/pipeline/transform_silver.py`), phiên bản v2 bổ sung engine SQL cục bộ **DuckDB 2.0.1 + Delta Lake (`deltalake` 1.7.0, không cần JVM)** tại `src/pipeline/transform_silver_duckdb.py` và `src/ingestion/delta_bronze.py` (chọn qua `python run_pipeline.py --engine duckdb|pandas`), đạt **100% parity** (`MD5 metadata_soup = e021bec75356abe06a0aa74b942d6448`), hỗ trợ ACID `MERGE` và Time Travel (xem `docs/delta_time_travel_demo.md`). Cấu hình PySpark/Iceberg thử nghiệm trước đây đã được lưu trữ sang `docs/future/spark_session.py` (không import trong luồng chính). Chi tiết đánh giá ngoại tuyến MovieLens và hạn chế hệ thống xem thêm tại `docs/movielens_license_and_eval.md` và `docs/LIMITATIONS.md`.

### 1.4. Tầng Đặc trưng và Tổng hợp (Gold Feature Store)

1. **Hợp nhất đa bảng (Multi-source Feature Merge)**: Script `src/pipeline/build_gold.py` thực hiện phép nối trái (Left Join) giữa `silver_movies`, `silver_credits` và `silver_keywords` theo khóa chính `id`.

<!-- AUTO:BEGIN THIET_KE_GOLD_STATS -->
2. **Quy mô Feature Store**: Bảng đặc trưng `gold_movies_features.parquet` chứa chính xác **23.373 bộ phim** và **21 thuộc tính**, dung lượng **22.117,84 KB** (~21,60 MB Parquet / 43,06 MB CSV, tiết kiệm 49,84%), tỷ lệ rỗng của `metadata_soup` đạt **0,0%** (23.373/23.373 bản ghi hợp lệ).
<!-- AUTO:END THIET_KE_GOLD_STATS -->

3. **Quản trị dòng chảy dữ liệu (Data Lineage & Audit)**: Mỗi tầng đều tự động xuất tệp manifest kiểm toán độc lập (`data/raw/bronze_manifest.json`, `data/silver/silver_manifest.json`, `data/gold/gold_manifest.json`) cùng nguồn số liệu tổng hợp `docs/facts.json` được kiểm tra tự động bởi `audit_project_sync.py`.

---

## PHẦN II: CƠ SỞ TOÁN HỌC VÀ THỰC NGHIỆM HAI MÔ HÌNH HỌC MÁY

### 2.1. Mô hình Gợi ý Phim theo Nội dung (Content-Based Recommendation Engine)

Mô hình được xây dựng dựa trên không gian vector (Vector Space Model) và độ tương đồng Cosine giữa các thuộc tính đặc trưng của tác phẩm điện ảnh:

#### A. Kỹ thuật Xây dựng 'Metadata Soup' Công thức V2 Tối ưu
$$\text{Soup}(m) = (\text{Overview} \times 2) \cup (\text{Genres} \times 2) \cup (\text{Keywords} \times 3) \cup (\text{Director} \times 2) \cup \text{Top\_Cast} \cup \text{Writers\_Producers} \quad (1)$$

- `Overview` ($\times 2$): định hình bối cảnh, tình huống truyện và chủ đề kịch bản.
- `Genres_Clean` ($\times 2$): giữ vững định hướng thể loại cốt lõi.
- `Keywords_Clean` ($\times 3$): nhấn mạnh mô-típ kịch bản chi tiết và phong cách nghệ thuật.
- `Director_Clean` ($\times 2$, giảm từ hệ số 3 ban đầu): cân bằng ảnh hưởng đạo diễn.
- `Top_Cast_Clean` và `Writers_Producers_Clean` ($\times 1$).

#### B. Biểu diễn Không gian Vector bằng TF-IDF Dưới Tuyến tính
Sử dụng `TfidfVectorizer` với `20.000` đặc trưng từ vựng, n-gram dải $(1, 2)$, `min_df=2`, `sublinear_tf=True`:
$$\text{TF}_{\text{sublinear}}(t, d) = 1 + \ln(\text{count}(t, d)) \quad \text{khi } \text{count}(t, d) > 0 \quad (2)$$
$$\text{IDF}_{\text{smooth}}(t, D) = \ln\left(\frac{1 + |D|}{1 + |\{d \in D : t \in d\}|}\right) + 1 \quad (3)$$
$$\mathbf{v}_d = \frac{\mathbf{v}_d}{\|\mathbf{v}_d\|_2} = \frac{\mathbf{v}_d}{\sqrt{\sum_{t=1}^{V} (\text{TF-IDF}(t, d, D))^2}} \quad (4)$$

#### C. Bộ nhớ Ma trận Thưa SciPy CSR và Tối ưu Truy vấn

<!-- AUTO:BEGIN THIET_KE_CSR_MEMORY -->
Ma trận đặc trưng TF-IDF kích thước $(23.373 \times 24.534)$ có **867.384** phần tử khác 0 (mật độ 0,1513%), được lưu dưới cấu trúc nén Compressed Sparse Row (CSR Matrix) gồm ba mảng:
- `data` (float64): **6,62 MiB**
- `indices` (int32): **3,31 MiB**
- `indptr` (int32): **0,089 MiB**
- **Tổng dung lượng ma trận CSR $M$**: **10,02 MiB**, tiết kiệm **99,77%** so với ma trận dày đặc `float64` kích thước $N \times V$ (**4,27 GiB**). (Lưu ý: hệ thống không dựng ma trận tương đồng đầy đủ $N \times N$ kích thước $23.373^2$ vốn tốn **4,07 GiB**.)
- **Tối ưu truy vấn thời gian thực**: Trong `__init__`, `MovieRecommender` tính sẵn chuyển vị CSR `_tfidf_T = tfidf_matrix.T.tocsr()` (**10,02 MiB**, không lưu vào tệp `.joblib`), đưa tổng RAM hai ma trận thưa lúc phục vụ lên ~**20,04 MiB**. Khi truy vấn, phép nhân thưa `tfidf_matrix[idx].dot(_tfidf_T)` kết hợp `np.argpartition` giảm độ trễ tính toán trung vị từ **30,9 ms** xuống **3,0 ms** (benchmark xen kẽ 200 lần, nhanh gấp **10,3×**); đo trong container Docker đạt **1,6 ms** tính toán (p95 **2,0 ms**) và **8,9 ms** toàn HTTP (p95 **12,1 ms**).
<!-- AUTO:END THIET_KE_CSR_MEMORY -->

#### D. Thuật toán Tái xếp hạng Tăng cường Chất lượng (Quality Re-ranking)
$$\text{FinalScore}(m_i) = 0,90 \cdot \text{CosineSim}(\mathbf{v}_q, \mathbf{v}_i) + 0,08 \cdot \text{NormRating}(m_i) + 0,02 \cdot \text{NormPop}(m_i) \quad (5)$$
với $\text{NormRating}(m_i) = \text{clip}(\text{vote\_average} / 10,0;\ 0,0;\ 1,0)$ và $\text{NormPop}(m_i) = \text{clip}(\text{popularity} / 100,0;\ 0,0;\ 1,0)$. Vector chất lượng `self._quality` được tính sẵn một lần trong `__init__`. Hệ thống hỗ trợ song song `sort_by='final'` và `sort_by='similarity'`.

---

### 2.2. Mô hình Phân tích Cảm xúc Bài nhận xét Khán giả (Sentiment Analysis Classifier — Biến thể B)

#### A. Kiến trúc Mô hình Tuyến tính và Bảo toàn Từ Phủ định
Văn bản bài đánh giá được vector hóa qua `TfidfVectorizer` (`10.000` đặc trưng, n-gram $(1, 2)$, `min_df=3`, `sublinear_tf=True`) với danh sách từ dừng là **từ dừng tiếng Anh của scikit-learn trừ 11 từ phủ định** (`not`, `no`, `never`, `nor`, `cannot`, `nothing`, `none`, `neither`, `nobody`, `nowhere`, `without`), sau đó đưa vào hồi quy Logistic:
$$z = \mathbf{w}^T \mathbf{x} + b \quad (6)$$
$$P(y = 1 \mid \mathbf{x}) = \sigma(z) = \frac{1}{1 + e^{-z}} \quad (7)$$

#### B. Cân bằng Trọng số Lớp trên Tập Huấn luyện Sạch & Hàm Mất mát

<!-- AUTO:BEGIN THIET_KE_SENTIMENT_METRICS -->
Tập dữ liệu sau lọc độ dài `word_count >= 10` gồm **16.288** bài (`total_reviews`), chia phân tầng 80/20 (`random_state=42`) trước khi loại bỏ các mẫu thiếu điểm/không đáng tin (`1.267` mẫu ở tập train và `322` mẫu ở tập test sạch). Tập huấn luyện sạch còn **11.763** mẫu gồm **9.224** bài tích cực (**78,4%**) và **2.870** bài tiêu cực (**24,4%**). Trọng số cân bằng lớp (`class_weight='balanced'`):
$$W_c = \frac{N_{\text{total}}}{2 \times N_c} \quad (8)$$
$$\implies W_{\text{neg}} = \frac{11.763}{2 \times 2.870} \approx 2,049, \quad W_{\text{pos}} = \frac{11.763}{2 \times 9.224} \approx 0,638$$

Hàm mất mát Binary Cross-Entropy có trọng số kết hợp điều chuẩn $L_2$ (chuẩn hóa trung bình theo $N$, tương đương mục tiêu $\frac{1}{2}\|\mathbf{w}\|_2^2 + C \sum_i L_i$ của scikit-learn chia cho $C \cdot N$) được tối ưu bằng giải thuật Quasi-Newton L-BFGS:
$$\mathcal{L}(\mathbf{w}, b) = -\frac{1}{N} \sum_{i=1}^{N} \left[ W_1 y_i \ln(\sigma(z_i)) + W_0 (1 - y_i) \ln(1 - \sigma(z_i)) \right] + \frac{1}{2 C N} \|\mathbf{w}\|_2^2 \quad (9)$$

#### C. Kết quả Nghiệm thu Định lượng — Biến thể B (Test sạch 2.936 mẫu, Test đầy đủ 3.258 mẫu, CV 5×3)

| Chỉ số đo lường | Tập test sạch (chính, 2.936 mẫu) | Tập test đầy đủ (phụ, 3.258 mẫu) | CV 5 fold × 3 lần lặp (tập sạch) | Rào chắn hồi quy SLA |
| :--- | :---: | :---: | :---: | :---: |
| **Accuracy** | **86,27%** | 85,57% | `0,8605 ± 0,0063` | `>= 0,83` |
| **Balanced Accuracy** | **82,25%** | 81,56% | `0,8208 ± 0,0088` | `>= 0,79` |
| **Macro F1-Score** | **81,72%** | 80,00% | `0,8146 ± 0,0082` | `>= 0,78` |
| **Weighted F1-Score** | **86,38%** | 85,90% | — | — |
| **ROC-AUC Score** | **0,9178** | 0,9096 | `0,9138 ± 0,0067` | `>= 0,89` |

**Chi tiết hiệu năng từng lớp trên tập test sạch (2.936 mẫu):**
- **Lớp Tiêu cực (Negative — 718 mẫu test)**: Precision = **70,9%** (`0,7092`); Recall = **74,4%** (`534/718`); F1-Score = **72,6%** (`0,7260`).
- **Lớp Tích cực (Positive — 2.218 mẫu test)**: Precision = **91,6%** (`0,9157`); Recall = **90,1%** (`1.999/2.218`); F1-Score = **90,8%** (`0,9084`).
- **Ma trận nhầm lẫn (Clean Test)**: `TN = 534`, `FP = 184` (tổng 718 âm), `FN = 219`, `TP = 1.999` (tổng 2.218 dương).
- **Dung lượng tệp mô hình**: **476,01 KB** (`models/sentiment_pipeline.joblib`, `scikit-learn 1.9.1`).
<!-- AUTO:END THIET_KE_SENTIMENT_METRICS -->

---

### 2.3. Phân tích Hạn chế Kỹ thuật và Hướng Phát triển (Technical Limitations)

Quá trình kiểm toán và thực nghiệm trên toàn bộ 4 tầng đã ghi nhận các hạn chế trọng yếu sau:

1. **Xung đột tựa đề (Title Collision)**: Kiểm toán trên `15.871` bộ phim phát hiện **520 tựa đề bị trùng lặp**, tác động đến **1.105 bộ phim** (`6,96%` kho dữ liệu), do phim làm lại hoặc trùng tên tiếng Anh (ví dụ: *Parasite* 1982 vs 2019). Chuẩn hóa khóa chính `movieId` số nguyên cho `/api/recommend/<int:movie_id>` và tách lớp tìm kiếm `/api/search` đã **loại bỏ rủi ro xung đột ở endpoint gợi ý**.
2. **Giới hạn ngữ nghĩa của mô hình n-gram tuyến tính trước phủ định & mỉa mai**:
   - Dù Biến thể B đạt `Macro F1 = 80,40%`, `ROC-AUC = 0,9061` trên tập test sạch (CV 5×3: `0,8042 ± 0,0080`), trên **7 kịch bản kiểm thử khó** (`tests/sentiment_scenarios.json`) mô hình chỉ đạt **3/7** (so với Baseline `2/7`), và trên **bộ 20 câu phủ định đơn giản** (`tests/negation_suite_20.json`) cả Baseline, A và B đều đạt **7/20** (`mean |P(pos) − 0,5| = 0,1752` ở Biến thể B).
   - Giữ 11 từ phủ định giúp sửa đúng câu phủ định tiêu cực ngắn (như Câu 6 `"Not good at all, do not watch."` chuyển từ `P(pos)=0,9666` xuống `0,3115`, và nâng nhóm 10 câu phủ định âm từ `2/10` lên `5/10`), nhưng lại đẩy một số câu phủ định dương (như `"The pacing does not drag..."`, `"I have no complaints..."`) sang phía tiêu cực (giảm từ `5/10` xuống `2/10`) do các unigram `not`/`no`/`never` mang trọng số âm trong mô hình tuyến tính túi từ. Mô hình cũng không xử lý được mỉa mai ẩn dụ và phủ định khoảng cách xa. *Hướng phát triển*: nâng cấp lên Transformer ngữ cảnh sâu (RoBERTa / PhoBERT).
3. **Thiên kiến phổ biến vùng miền (Indie/Regional Bias) & bão hòa `popularity/100`**:
   - Với bộ trọng số an toàn `0,90/0,08/0,02`, khi truy vấn phim Việt Nam *Furie (2019)*, phần tiếp theo *Furies (2022)* (`sim=0,2374`, `pop=2,19`) giữ vững vị trí **#1** (`final=0,2701`) trước *The Furious (2026)* (`sim=0,1730`, `pop=75,15`, `final=0,2359`). Tuy nhiên phép chuẩn hóa `clip(popularity / 100, 0, 1)` bị bão hòa về `1,0` ở **136 phim** (`0,86%` kho dữ liệu).
4. **Mù tông màu và thể loại phụ (Sub-genre Tone Blindness)**:
   - Khi truy vấn *Interstellar (2014)*, phim hài Ý *Holiday on Mars (2020)* vẫn đứng **#1** (`sim=0,2675`) do chia sẻ từ khóa IDF cao (`wormhole`, `black hole`, `time travel`). Tương tự, với *Inception (2010)*, ba vị trí đầu là phim hoạt hình về giấc mơ (*Dreambuilders*, *Twice Upon a Time*, *Little Nemo*). Điều này khẳng định nhu cầu ứng dụng Dense Embeddings (Sentence-Transformers) trong tương lai.
5. **Hạn chế dữ liệu, nhãn và phân chia tập kiểm thử**:
   - Nhãn cảm xúc suy từ điểm người dùng theo ngưỡng `rating >= 6,0` (nhãn yếu, không phải gán nhãn thủ công); `1.074` bài đánh giá thiếu điểm phải đánh dấu `unlabeled` và loại khỏi huấn luyện.
   - Tập train/test sentiment được chia phân tầng theo từng bài review, chưa chia nhóm theo `movieId` (có thể có chung tên phim/nhân vật giữa train và test).
   - **1.128 phim** (`7,11%`) không có từ khóa (`keywords_clean` rỗng), làm giảm tín hiệu đặc trưng trong `metadata_soup`.
   - Hai bảng `links.csv` và `ratings.csv` ở tầng Bronze là dữ liệu giả lập tương thích lược đồ MovieLens, không được sử dụng ở tầng Silver/Gold.
6. **Hạn chế gợi ý & vận hành thời gian thực**:
   - Phiên bản v2 đã bổ sung gợi ý cá nhân hóa lai theo hồ sơ vị người dùng (`/api/recommend/personal`, SQLite ẩn danh) với trọng số tách riêng **`0,50 / 0,25 / 0,25`** (TMDb Bayesian `vote_average` + `log1p(vote_count)`, đạt `NDCG@10 = 0,0709`, tương đương `most_popular_train_only` `0,0729`, khác ở độ phủ `5,28%` vs `1,10%` và đa dạng `0,9332` vs `0,9688`; còn nguy cơ rò rỉ tích lũy từ `vote_count`), trong khi `/api/recommend/<id>` giữ nguyên **`0,90 / 0,08 / 0,02`**. Đối chiếu ngoại tuyến (`tests/baselines/phase10_eval.json`) cho thấy nội dung thuần (`0,0294`) yếu hơn lọc cộng tác `item_knn_user_cf` (`0,0865`, gấp ~3×), nhưng `item_knn_user_cf` không khác bản lai không rò rỉ (`0,0843`) có ý nghĩa thống kê (`+0,0022 [-0,0090, 0,0134]`). Thí nghiệm *"co-liked"* trùng với `last_item` (`0,0141` / `0,0175`) và `genre/director overlap` (`88,22%` / `8,63%`) chỉ dùng để mô tả. Hướng phát triển: thêm `Item-kNN` huấn luyện từ phản hồi người dùng sản phẩm khi đủ dữ liệu (MovieLens chỉ dùng để đánh giá).
   - Phim mới nạp qua Fast-Path được trả về với `"recommendable": false` và `/api/recommend/<id>` trả `HTTP 404` (`NOT_IN_MODEL_YET`), và đã kiểm chứng đầu-cuối chuyển sang `HTTP 200` sau lần chạy `src/pipeline/refresh_pipeline.py` kết hợp hot reload (có khóa tệp `pipeline_lock.py` chống ghi chồng).
   - `docs/future/spark_session.py` là cấu hình tham khảo cho cụm lớn, không import vào pipeline chạy chính (v2 dùng DuckDB + Delta Lake cục bộ).
   - Việc phân phối lại dữ liệu thô và poster chịu ràng buộc bởi điều khoản sử dụng API của TMDb (yêu cầu ghi nguồn và hạn chế tái phân phối dữ liệu thô công khai).

---

## PHẦN III: ĐẶC TẢ KỸ THUẬT TẦNG PHỤC VỤ (SERVING SPECIFICATION)

### 3.1. Thiết Kế Hệ Thống REST API Backend & Web UI (`src/serving/app.py`, `src/serving/static/index.html`)

Tầng Serving được đóng gói trên Docker `python:3.14-slim`, chạy bằng **Gunicorn (`--workers 1 --threads 4 --timeout 60`)** với người dùng không phải root (`appuser`, `uid 1000`), CORS cấu hình qua biến môi trường `CORS_ORIGINS` (mặc định cùng nguồn gốc vì giao diện tĩnh phục vụ trực tiếp tại `/`):
1. **Giao diện Web tĩnh (`GET /`)**: Trang đơn HTML/JS phục vụ tìm kiếm có poster TMDb (`w185`), xem Top-10 gợi ý, kiểm thử sentiment (hiển thị cả cảnh báo độ tin cậy thấp lẫn cảnh báo văn bản ngắn `< 10` từ) và dòng ghi nguồn TMDb ở chân trang.
2. **Giám sát Sức khỏe (`GET /api/health`)**: Trả `HTTP 200`, đọc động metadata Biến thể B và chỉ số `clean_test` từ `models/sentiment_metrics.json`, trạng thái Fast-Path (`ENABLED` hoặc `DISABLED` kèm lý do, `timeout_seconds=5,0`, `retries=1`), và bộ đếm rate limit đã cắt bỏ timestamp quá 60 giây dưới `threading.Lock`.
3. **Tìm kiếm & Phân giải Ứng viên (`GET /api/search?q=<query>&limit=<n>`)**: Tìm chuỗi con literal (`regex=False`) trên cột `_titles_lower` tính sẵn, giới hạn `q <= 100` ký tự, trả về schema thống nhất (`movieId`, `language`, `poster_path`, `vote_count`, `recommendable`) qua hàm `serialize_movie()` chặn `NaN` và làm phẳng `genres`. Khi Fast-Path bị tắt (thiếu `TMDB_API_KEY` hoặc chưa mount `./data/raw`), endpoint thống nhất trả **`HTTP 200`** với `source: "cache_miss"` và `notice` nêu rõ lý do.
4. **Gợi ý theo Khóa chính (`GET /api/recommend/<int:movie_id>?top_k=<k>&sort_by=<mode>`)**: Trả Top-K gợi ý theo `sort_by='final'` hoặc `'similarity'`; trả `HTTP 404` JSON với `error_code: "NOT_IN_MODEL_YET"` cho phim vừa nạp qua Fast-Path và `"MOVIE_NOT_FOUND"` cho mã không tồn tại.
5. **Phân tích Cảm xúc (`POST /api/sentiment`)**: Kiểm tra kiểu chuỗi, giới hạn `5.000` ký tự và `MAX_CONTENT_LENGTH = 64 KB`; gọi `predict_proba()` **một lần duy nhất**; trả đồng thời cờ `confidence: "low"` kèm `warning` khi $|P_{\text{pos}} - P_{\text{neg}}| < 0,20$ và `short_text_warning` khi văn bản dưới `10` từ.
6. **Xử lý lỗi JSON toàn cục**: Mọi mã lỗi `400`, `404`, `405`, `413`, `500` đều trả cấu trúc JSON thống nhất, ghi log qua `app.logger.exception` (đã làm sạch khóa API) và không rò rỉ stack trace ra client.

### 3.2. Kiến Trúc Luồng Kép Phục vụ (Dual-Path Serving Architecture)

Khi gặp Cache Miss và Fast-Path đang `ENABLED` (có `TMDB_API_KEY` + có mount `./data/raw:/app/data/raw`):
- **Nhánh Nhanh (Fast-Path Serving)**: Gọi TMDb API với `timeout=5,0s`, `retries=1`, làm phẳng `genres`, trả về ngay với `"recommendable": false` và ghi nhận `movieId` vào tập tạm để `/api/recommend/<id>` trả `NOT_IN_MODEL_YET`.
- **Nhánh Chậm (Slow-Path Micro-Ingestion)**: Bảo vệ bởi `threading.Lock` và bảng `_known_ids` nạp từ `movies_metadata.csv` (chống ghi trùng kể cả sau khi khởi động lại container), ghi nối tiếp đồng bộ vào đủ **6 bảng Bronze** (`movies_metadata.csv`, `credits.csv`, `keywords.csv`, `links.csv`, `ratings.csv`, `reviews.csv`).
- *(Ghi chú đồng thời: Một `requests.Session` dùng chung giữa 4 luồng chấp nhận được dưới giới hạn 10 lượt gọi/phút của Fast-Path.)*

### 3.3. Cơ Chế Khởi Động Ấm Động Cơ Suy Luận (Engine Warmup)

Ngay lúc khởi động server, hệ thống chạy một lượt suy luận mẫu cho cả `sentiment_pipeline` và `recommender` để triệt tiêu độ trễ khởi động lạnh (Cold-Start) cho yêu cầu người dùng đầu tiên.

### 3.4. Kết quả Đo Độ trễ Thực tế trong Container (Latency Benchmarks)

<!-- AUTO:BEGIN THIET_KE_SERVING_LATENCY -->
Đo bằng kịch bản `tools/benchmark_api.py` (**100 lần gọi sau 5 lần khởi động**, máy khách Python chạy trực tiếp **bên trong container Docker** gọi `http://127.0.0.1:5000`, Gunicorn `1 worker × 4 threads`, `python:3.14-slim` trên Docker Desktop / Windows 11):

| Endpoint / Hạng mục đo | Trung vị (median) | p95 | Ghi chú |
| :--- | :---: | :---: | :--- |
| **Recommender tính toán (`query_latency_ms`)** | **1,6 ms** | **2,0 ms** | Số chính kiểm định SLA `< 25 ms` |
| **`GET /api/recommend/155?top_k=10` (toàn HTTP)** | **8,9 ms** | **12,1 ms** | Bao gồm HTTP + JSON serialization |
| **`GET /api/search?q=batman&limit=10` (toàn HTTP)** | **12,3 ms** | **18,6 ms** | Tra cứu `_titles_lower` với `regex=False` |
| **`POST /api/sentiment` (toàn HTTP)** | **5,7 ms** | **7,4 ms** | 1 lượt `predict_proba()` duy nhất |

*Ghi chú về chi phí chuyển cổng máy chủ Windows*: Khi gọi từ máy chủ Windows qua lớp chuyển cổng Docker Desktop (WSL2), trung vị tương đương (9,3 ms / 12,6 ms / 7,4 ms) nhưng đuôi p95 tăng lên 27,4–35,5 ms do chi phí cầu nối mạng WSL2, không phản ánh năng lực xử lý thực của server.
<!-- AUTO:END THIET_KE_SERVING_LATENCY -->

---

*Tài liệu kỹ thuật này được đồng bộ tự động từ `docs/facts.json` và kiểm định nhất quán bởi `audit_project_sync.py`.*
