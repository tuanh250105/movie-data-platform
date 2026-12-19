# BÁO CÁO TIẾN ĐỘ DỰ ÁN DATA PLATFORM & AI
### *Hệ thống Thu thập, Quản trị Dữ liệu Điện ảnh theo Kiến trúc Medallion và Học máy Phục vụ Gợi ý Phim*

- **Cơ quan:** Trường Đại học Sư phạm Kỹ thuật TP. Hồ Chí Minh — Khoa Công nghệ Thông tin
- **Bộ phận thực hiện:** Data Engineering & Machine Learning
- **Tác giả / Kỹ sư chính:** Lê Trần Tuấn Anh (MSSV: 23133003)
- **Thời điểm báo cáo:** Cập nhật ngày **19/12/2026** *(Đồng bộ tự động từ `docs/facts.json`)*
- **Trạng thái tổng thể:** **COMPLETED (Hoàn thành 100% 4 tầng kỹ thuật + Docker Serving + Kiểm thử)**

---

## CHƯƠNG I: BÁO CÁO TIẾN ĐỘ THỰC HIỆN VÀ NGHIỆM THU KỸ THUẬT

### 1.1. Bảng Dashboard Theo dõi Tiến độ Toàn trình (Progress Dashboard)

| STT | Hạng mục công việc | Tầng kiến trúc | Trọng số | Trạng thái | % Đạt | Nghiệm thu kỹ thuật |
| :---: | :--- | :--- | :---: | :---: | :---: | :--- |
| **1** | **Data Ingestion (Batch & On-Demand)** | Ingestion / Bronze | 15% | **COMPLETED** | **100%** | 15.871 phim, 14.618 review; 4 nhóm phân loại + 6 luồng nền; Schema Guard & log sanitization |
| **2** | **Lakehouse Storage (Parquet Sync)** | Storage Layer | 15% | **COMPLETED** | **100%** | Đồng bộ CSV + Parquet Snappy cho Bronze/Silver/Gold (tiết kiệm 62,37%–61,44%) |
| **3** | **Data Cleansing & Unlabeled Integrity** | Silver ETL | 15% | **COMPLETED** | **100%** | 0% trùng lặp, phẳng hóa JSON, gắn cờ 1.074 review unlabeled (13.544 có điểm: 76,0%/23,9%) |
| **4** | **Gold Feature Store (Metadata Soup V2)** | Gold Layer | 15% | **COMPLETED** | **100%** | 15.871 phim × 20 cột (14,82 MB Parquet); 0,0% null metadata_soup |
| **5** | **Machine Learning (Recommender & Sentiment B)** | AI / Models | 20% | **COMPLETED** | **100%** | Recommender 1,6 ms (CSR 11,31 MiB); Sentiment B Macro F1 80,40% / CV 0,8042 |
| **6** | **Serving REST API & Static Web UI** | Serving Tier | 10% | **COMPLETED** | **100%** | Flask + Gunicorn, 11 kiểm thử đơn vị (mock TMDb), Web UI tại /, JSON error handlers, cảnh báo < 10 từ |
| **7** | **Containerization & MLOps (Docker)** | Deployment | 10% | **COMPLETED** | **100%** | Dockerfile python:3.14-slim, non-root appuser (uid 1000), healthcheck urllib, mount ./data/raw |

### 1.2. Bảng Kiểm toán Dữ liệu và Hiệu năng Lưu trữ (Storage & Data Scale Audit)

| Tầng dữ liệu | Bảng chính | Định dạng | Số bản ghi | Số cột | Size Parquet | Size CSV thô | Tỷ lệ tiết kiệm |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Bronze (Raw)** | 6 bảng (movies_metadata, credits, keywords, links, ratings, reviews) | Parquet + CSV | **93.973** | 21 (movies) | **41,54 MB** | 110,38 MB | **Tiết kiệm 62,37%** |
| **Silver (Clean)** | 4 bảng (silver_movies, silver_credits, silver_keywords, silver_reviews) | Parquet + CSV | **62.231** | 24 (movies) | **45,12 MB** | 117,01 MB | **Tiết kiệm 61,44%** |
| **Gold (Features)** | gold_movies_features | Parquet + CSV | **15.871** | 20 | **14,82 MB** | 29,87 MB | **Tiết kiệm 50,39%** |

### 1.3. Bảng Nghiệm thu Hiệu năng Mô hình Học máy (Machine Learning Benchmarks)

| Mô hình AI | Thuật toán áp dụng | Tập dữ liệu kiểm thử | Chỉ số đánh giá chính | Độ trễ phản hồi (trong container) | Trạng thái |
| :--- | :--- | :--- | :--- | :---: | :---: |
| **Content-Based Recommender** | TF-IDF (20.000 từ) + CSR M & M.T + argpartition | 15.871 phim (0,0% null soup) | CSR 11,31 MiB (serving ~22,64 MiB); tái xếp hạng 0,90/0,08/0,02 | **1,6 ms tính toán (p95 2,0 ms); 8,9 ms HTTP** | **PASSED** |
| **Sentiment Classifier (Biến thể B)** | Negation-Preserving TF-IDF (10.000 từ) + Balanced LR | Train sạch 10.776 | Test sạch 2.704 (Full 2.905) | Acc 85,39% | BalAcc 81,23% | Macro F1 80,40% | ROC-AUC 0,9061 (CV 5×3 F1: 0,8042 ± 0,0080) | **5,7 ms HTTP (p95 7,4 ms)** | **PASSED** |

#### Chi tiết Chỉ số Phân loại Cảm xúc — Biến thể B (Tập test sạch 2.704 mẫu):
- **Lớp Positive (2.060 mẫu):** Precision: 91,44% | Recall: 89,17% | F1-Score: 90,29%
- **Lớp Negative (644 mẫu):** Precision: 67,91% | Recall: 73,29% | F1-Score: 70,50%
- **Chỉ số tổng hợp (Clean Test):** Accuracy: **85,39%** | Balanced Accuracy: **81,23%** | Macro F1: **80,40%** | Weighted F1: **85,58%** | ROC-AUC: **0,9061**
- **Tập test đầy đủ (2.905 mẫu, phụ):** Accuracy: 84,61% | Balanced Accuracy: 80,56% | Macro F1: 78,87% | ROC-AUC: 0,8982
- **Kiểm định chéo 5 fold × 3 lần lặp (tập sạch):** Accuracy `0,8513 ± 0,0066` | Balanced Accuracy `0,8182 ± 0,0075` | Macro F1 `0,8042 ± 0,0080` | ROC-AUC `0,9086 ± 0,0042`
- **Phương pháp đo độ trễ Serving**: 100 lần gọi sau 5 warmup bên trong container Docker (`localhost:5000`, Gunicorn `1w × 4t`). Recommender tính toán **1,6 ms** (p95 2,0 ms), `/api/recommend` HTTP **8,9 ms** (p95 12,1 ms), `/api/search` **12,3 ms** (p95 18,6 ms), `/api/sentiment` **5,7 ms** (p95 7,4 ms). *(Ghi chú: đo từ máy chủ Windows qua WSL2 có p95 27,4–35,5 ms do chi phí chuyển cổng.)*

### 1.4. Bảng Tổng hợp Sự cố Kỹ thuật & Giải pháp Đã Xử lý (Troubleshooting Matrix)

| Sự cố kỹ thuật | Triệu chứng & Tác động | Nguyên nhân gốc rễ (Root Cause) | Giải pháp kỹ thuật đã áp dụng |
| :--- | :--- | :--- | :--- |
| **Lỗi ngắt dòng CSV trong Power BI** | Power BI Desktop báo lỗi cột khi đọc CSV thô | Trường overview chứa ký tự \r\n khiến trình phân tích CSV ngắt dòng sai | Chuẩn hóa Regex loại bỏ \r\n trong transform_silver.py và đọc trực tiếp tệp Silver Parquet Snappy |
| **Mất cân bằng nhãn & 1.074 review thiếu điểm** | Tập có điểm lệch 76,0% dương / 23,9% âm; review thiếu điểm từng bị gán mặc định 7,0 | TMDb cho phép review không chấm sao; gán 7,0 làm nhiễu tập huấn luyện | Vá bronze_schema.py ghi rỗng; Silver gắn unlabeled (1.074 dòng); Biến thể B loại khỏi train & dùng class_weight='balanced' (Recall lớp âm 73,3%) |
| **Bộ nhớ ma trận & độ trễ CSR×CSC** | Ma trận dày N×V tốn 2,36 GiB; nhân t[idx].dot(t.T) tốn ~30,9 ms | t.T ở dạng CSC gây phép nhân CSR×CSC chậm | Dùng SciPy CSR (11,31 MiB, tiết kiệm 99,53%) + tính sẵn _tfidf_T trong __init__ (~22,64 MiB) + np.argpartition, giảm còn 3,0 ms (10,3×) |
| **Bảo mật & đóng gói Docker Serving** | Flask dev server, chạy bằng root, thiếu regex=False ở /api/search, nguy cơ lộ api_key trong log | Cấu hình nguyên mẫu ban đầu chưa tối ưu cho production | Chuyển sang Gunicorn (1w×4t), python:3.14-slim, non-root uid 1000, regex=False, sanitize_log_message(), 11 kiểm thử API |

### 1.5. Trạng thái Triển khai & Hướng Phát triển Tiếp theo
1. **Đóng gói Container Docker (`Dockerfile`, `docker-compose.yml`) — ĐÃ HOÀN THÀNH:** Đóng gói `python:3.14-slim` + Gunicorn + non-root user (`uid 1000`) + Web UI tĩnh tại `/` + bộ điều phối tối thiểu `run_pipeline.py`.
2. **Tích hợp Điều phối Toàn trình (Dagster / Airflow) — Hướng phát triển:** Mở rộng từ `run_pipeline.py` sang DAG có lịch chạy định kỳ và cảnh báo tự động.
3. **Power BI Service Gateway & PySpark/Iceberg Cluster — Hướng phát triển:** Thiết lập Scheduled Refresh lên Power BI Service và tích hợp `spark_session.py` khi dữ liệu vượt quy mô máy đơn.

---

## CHƯƠNG V: PHÂN TÍCH TOÁN HỌC VÀ CƠ CHẾ ÁP DỤNG CÁC MÔ HÌNH PHÂN TÍCH

### 5.1. Mô hình Gợi ý Phim theo Nội dung (Content-Based Filtering — Công thức V2)
$$\text{Soup}(m) = (\text{Overview} \times 2) \cup (\text{Genres} \times 2) \cup (\text{Keywords} \times 3) \cup (\text{Director} \times 2) \cup \text{Top\_Cast} \cup \text{Writers\_Producers} \quad (1)$$
$$\text{FinalScore}(m_i) = 0,90 \cdot \text{CosineSim}(\mathbf{v}_q, \mathbf{v}_i) + 0,08 \cdot \text{NormRating}(m_i) + 0,02 \cdot \text{NormPop}(m_i) \quad (5)$$
Ma trận thưa CSR `15.871 × 20.000` (`982.996` phần tử khác 0) tiêu tốn **11,31 MiB** (`data` 7,50 MiB + `indices` 3,75 MiB + `indptr` 0,061 MiB), tiết kiệm **99,53%** so với ma trận dày 2,36 GiB (cộng thêm `_tfidf_T` lúc phục vụ tổng ~**22,64 MiB**).

### 5.2. Mô hình Phân tích Cảm xúc Khán giả (Sentiment Classifier — Biến thể B)
Giữ lại 11 từ phủ định trong TF-IDF (`10.000` đặc trưng) và cân bằng trọng số lớp trên tập huấn luyện sạch (10.776 mẫu: 8.201 dương / 2.575 âm):
$$W_c = \frac{N_{\text{total}}}{2 \times N_c} \quad (8)$$
$$\implies W_{\text{neg}} = \frac{10.776}{2 \times 2.575} \approx 2,092, \quad W_{\text{pos}} = \frac{10.776}{2 \times 8.201} \approx 0,657$$
$$\mathcal{L}(\mathbf{w}, b) = -\frac{1}{N} \sum_{i=1}^{N} \left[ W_1 y_i \ln(\sigma(z_i)) + W_0 (1 - y_i) \ln(1 - \sigma(z_i)) \right] + \frac{1}{2 C N} \|\mathbf{w}\|_2^2 \quad (9)$$

### 5.3. Bảng Đối chiếu Công thức Toán học — Triển khai Mã nguồn — Trích dẫn Tham khảo

| Ký hiệu | Tên công thức | Biểu thức tóm tắt | File & Hàm triển khai | Trích dẫn |
| :---: | :--- | :--- | :--- | :---: |
| **CT (1)** | Metadata Soup V2 | Soup = 2×Overview ∪ 2×Genres ∪ 3×Keywords ∪ 2×Director ∪ Cast ∪ Writers | `src/pipeline/build_gold.py: build_gold_features()` | Lops et al. (2011) [2] |
| **CT (2–4)** | Sublinear TF-IDF | TF = 1 + ln(count), IDF = ln((1+N)/(1+DF)) + 1, chuẩn L2 | `src/models/train_recommendation.py: TfidfVectorizer()` | Salton & Buckley (1988) [1] |
| **CT (5)** | Cosine + Quality Boost V2 | FinalScore = 0,90×Sim + 0,08×NormRating + 0,02×NormPop | `src/models/train_recommendation.py: MovieRecommender.recommend()` | Pedregosa et al. (2011) [5] |
| **CT (6–7)** | Sigmoid Hypothesis | P(y=1|x) = σ(w^T x + b) = 1 / (1 + e^-z) | `src/models/train_sentiment.py: LogisticRegression()` | Hosmer et al. (2013) [3] |
| **CT (8)** | Balanced Class Weights | W_c = N / (2 N_c) ⇒ W_neg = 2,092, W_pos = 0,657 | `src/models/train_sentiment.py: class_weight='balanced'` | He & Garcia (2009) [4] |
| **CT (9)** | Weighted BCE + L2 Loss | L(w,b) = -(1/N)Σ[W1 y ln(p) + W0 (1-y) ln(1-p)] + (1/(2CN))||w||^2 | `src/models/train_sentiment.py: solver='lbfgs', C=1.0` | Nocedal & Wright (2006) [6] |

---

## CHƯƠNG VI: PHÂN TÍCH HẠN CHẾ KỸ THUẬT VÀ ĐỊNH HƯỚNG PHÁT TRIỂN

### 6.1. Xung đột tựa đề (Title Collision)
Phát hiện 520 tựa đề trùng lặp tác động 1.105 phim (6,96%). Chuẩn hóa khóa chính movieId số nguyên loại bỏ rủi ro xung đột ở endpoint gợi ý.

### 6.2. Giới hạn ngữ nghĩa tuyến tính (phủ định & mỉa mai)
Biến thể B đạt 3/7 kịch bản khó và 7/20 câu phủ định đơn giản (giữ 11 từ phủ định sửa đúng Câu 6 và nhóm phủ định âm 5/10 nhưng chuyển lỗi sang nhóm phủ định dương 2/10). Chưa xử lý được mỉa mai ẩn dụ và phủ định khoảng cách xa.

### 6.3. Mù tông màu & thể loại phụ (Interstellar / Inception)
Interstellar (2014) vẫn gợi ý #1 là phim hài Ý Holiday on Mars (2020) (Sim 0,2675); Inception (2010) gợi ý 3 phim hoạt hình về giấc mơ (Dreambuilders, Twice Upon a Time, Little Nemo) do TF-IDF khớp từ khóa bề mặt.

### 6.4. Thiên kiến vùng miền & bão hòa popularity/100
Trọng số V2 (0,90/0,08/0,02) giúp Furies (2022) đứng #1 cho Furie (2019) (0,2701 > 0,2359 của The Furious 2026), nhưng chuẩn hóa popularity/100 bị bão hòa ở 136 phim (0,86%).

### 6.5. Hạn chế dữ liệu, nhãn và phân hoạch
Nhãn cảm xúc suy từ ngưỡng rating >= 6,0 (1.074 review unlabeled); chia train/test theo review chưa nhóm theo movieId; 1.128 phim (7,11%) thiếu keywords; links.csv và ratings.csv là dữ liệu giả lập không dùng ở Silver/Gold.

### 6.6. Vận hành thời gian thực & hạ tầng mở rộng
Phim mới từ Fast-Path trả recommendable=false và /api/recommend trả 404 NOT_IN_MODEL_YET (đã kiểm chứng chuyển sang 200 sau refresh_pipeline.py + hot reload với khóa tệp chống ghi chồng); /api/recommend/personal (0,50/0,25/0,25, TMDb Bayesian + log1p(vote_count)) đạt NDCG@10 = 0,0710, tương đương most_popular_train_only (0,0727, không vượt), khác ở độ phủ 5,23% vs 1,10% và đa dạng 0,9332 vs 0,9688 (còn nguy cơ rò rỉ tích lũy); chưa triển khai lọc cộng tác trên dữ liệu người dùng thật; docs/future/spark_session.py chỉ là cấu hình tham khảo; dữ liệu và poster chịu điều khoản TMDb.

---

## CHƯƠNG VII: DANH MỤC TÀI LIỆU THAM KHẢO KHOA HỌC (REFERENCES)

- **[1]** Salton, G., & Buckley, C. (1988). Term-weighting approaches in automatic text retrieval. Information Processing & Management, 24(5), 513–523.
- **[2]** Lops, P., De Gemmis, M., & Semeraro, G. (2011). Content-based recommender systems: State of the art and trends. In Recommender Systems Handbook (pp. 73–105). Springer.
- **[3]** Hosmer Jr, D. W., Lemeshow, S., & Sturdivant, R. X. (2013). Applied Logistic Regression (3rd ed.). John Wiley & Sons.
- **[4]** He, H., & Garcia, E. A. (2009). Learning from imbalanced data. IEEE Transactions on Knowledge and Data Engineering, 21(9), 1263–1284.
- **[5]** Pedregosa, F., Varoquaux, G., Gramfort, A., et al. (2011). Scikit-learn: Machine learning in Python. Journal of Machine Learning Research, 12, 2825–2830.
- **[6]** Nocedal, J., & Wright, S. (2006). Numerical Optimization (2nd ed.). Springer. (L-BFGS Algorithm, pp. 176–180).
- **[7]** Armbrust, M., Ghodsi, A., Xin, R., & Zaharia, M. (2021). Lakehouse: A new generation of open platforms that unify data warehousing and advanced analytics. CIDR 2021.
- **[8]** Apache Arrow & Parquet Project. (2026). Apache Parquet Format Specification. Apache Software Foundation.
- **[9]** The Movie Database (TMDb). (2026). TMDb API v3 Documentation. https://developer.themoviedb.org/docs.
