# BÁO CÁO TIẾN ĐỘ DỰ ÁN DATA PLATFORM & AI
### *Hệ thống Thu thập, Quản trị Dữ liệu Điện ảnh theo Kiến trúc Medallion và Học máy Phục vụ Gợi ý Phim*

- **Cơ quan:** Trường Đại học Sư phạm Kỹ thuật TP. Hồ Chí Minh — Khoa Công nghệ Thông tin
- **Bộ phận thực hiện:** Data Engineering & Machine Learning Team  
- **Tác giả / Kỹ sư chính:** Lê Trần Tuấn Anh (MSSV: 23133003)  
- **Thời điểm báo cáo:** Cập nhật ngày **30/09/2026** *(Nghiệm thu toàn trình giai đoạn Lakehouse & AI)*  
- **Trạng thái tổng thể:** **COMPLETED (Đạt 100% khối lượng kỹ thuật cốt lõi và Serving API)**

---

## CHƯƠNG I: BÁO CÁO TIẾN ĐỘ THỰC HIỆN VÀ NGHIỆM THU KỸ THUẬT

### 1.1. Bảng Dashboard Theo dõi Tiến độ Toàn trình (Progress Dashboard)

| STT | Hạng mục công việc | Tầng kiến trúc | Trọng số | Trạng thái | % Đạt | Nghiệm thu kỹ thuật |
| :---: | :--- | :--- | :---: | :---: | :---: | :--- |
| **1** | **Data Ingestion (Batch Ingestion)** | Ingestion / Bronze | 20% | **COMPLETED** | **100%** | Cào 15.871 phim, 14.618 review; bộ lọc 4 lớp, Fair-Share |
| **2** | **Lakehouse Storage (Parquet Sync)** | Storage Layer | 15% | **COMPLETED** | **100%** | Đồng bộ 100% Parquet Snappy cho Bronze, Silver, Gold |
| **3** | **Data Cleansing & JSON Flattening** | Silver ETL | 20% | **COMPLETED** | **100%** | 0% trùng lặp, schema nghiêm ngặt, xử lý triệt để ký tự xuống dòng |
| **4** | **Feature Store & Metadata Soup** | Gold Layer | 15% | **COMPLETED** | **100%** | Tổng hợp Metadata Soup 15.871 phim; tỷ lệ rỗng đạt 0.0% |
| **5** | **Machine Learning Model Training** | AI / Models | 15% | **COMPLETED** | **100%** | Recommender (< 17ms) & Sentiment Classifier (F1: 80.37%) |
| **6** | **Serving API & BI Consumption** | Serving Tier | 15% | **COMPLETED** | **100%** | Flask REST API nghiệm thu 11 smoke test, health check, CORS, rate limit, confidence guard |

---

### 1.2. Bảng Kiểm toán Dữ liệu và Hiệu năng Lưu trữ (Storage & Data Scale Audit)

| Tầng dữ liệu | Bảng chính | Định dạng | Số bản ghi | Số cột | Size Parquet | Size CSV thô | Tỷ lệ tiết kiệm |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Bronze (Raw)** | `movies_metadata`, `credits`, `reviews`... | Parquet + CSV | **93.973** | 21 (movies) | **39.7 MB** | 105.1 MB | **Tiết kiệm 62.2%** |
| **Silver (Clean)** | `silver_movies`, `silver_credits`... | Parquet + CSV | **62.231** | 24 (movies) | **43.1 MB** | 116.6 MB | **Tiết kiệm 63.0%** |
| **Gold (Features)** | `gold_movies_features` | Parquet + CSV | **15.871** | 21 | **13.9 MB** | 24.8 MB | **Tiết kiệm 43.9%** |

---

### 1.3. Bảng Nghiệm thu Hiệu năng Mô hình Học máy (Machine Learning Benchmarks)

| Mô hình AI | Thuật toán áp dụng | Tập dữ liệu kiểm thử | Chỉ số đánh giá chính | Độ trễ phản hồi | Trạng thái |
| :--- | :--- | :--- | :--- | :---: | :---: |
| **Content-Based Recommender** | TF-IDF (20.000 từ) + Cosine CSR Matrix | 15.871 phim (Metadata Soup 0% null) | Top-N Cosine Relevance Score; Sparse Matrix 7.2 MB | **15.7 ms – 26.7 ms** | **PASSED** |
| **Sentiment Classifier** | TF-IDF + Balanced Logistic Regression | 14.524 reviews (Stratified 80/20: 2.905 test) | Accuracy: 85.78% \| Macro F1: 80.37% \| ROC-AUC: 0.8989 | **< 5 ms** | **PASSED** |

#### Báo cáo Chi tiết Chỉ số Phân loại Cảm xúc (Classification Report):
- **Lớp Positive (Tích cực):** Precision: 92.58% | Recall: 88.85% | F1-Score: 90.68%
- **Lớp Negative (Tiêu cực):** Precision: 65.71% | Recall: 75.00% | F1-Score: 70.05%
- **Chỉ số tổng hợp:** Accuracy: 85.78% | Balanced Accuracy: 81.93% | Macro F1: 80.37% | Weighted F1: 86.11% | ROC-AUC: 0.8989

---

### 1.4. Bảng Tổng hợp Sự cố Kỹ thuật & Giải pháp Đã Xử lý (Troubleshooting Matrix)

| Sự cố kỹ thuật | Triệu chứng & Tác động | Nguyên nhân gốc rễ (Root Cause) | Giải pháp kỹ thuật đã áp dụng |
| :--- | :--- | :--- | :--- |
| **Lỗi ngắt dòng CSV trong Power BI** | Power BI báo 'Errors in silver_movies', tự sinh query Kept Errors | Trường `overview` chứa ký tự `
`, Power BI dùng `QuoteStyle.None` ngắt dòng làm text rơi vào cột `id` | Chuẩn hóa Regex loại bỏ `
` trong `transform_silver.py` và chuyển đổi đồng bộ 100% sang Parquet nhị phân |
| **Mất cân bằng nhãn bài đánh giá** | Số bài khen (80%) áp đảo bài chê (20%), mô hình ban đầu bỏ qua bài chê | Tỷ lệ phân bố tự nhiên trên TMDb thiên lệch; hàm mất mát thông thường phạt đều 2 lớp | Áp dụng `class_weight='balanced'` trong Logistic Regression, nâng Recall lớp chê lên 75.0% |
| **Bộ nhớ ma trận tương đồng quá lớn** | Ma trận tương đồng 15.871 x 15.871 dạng Dense tốn gần 1.8 GB RAM | Phần lớn các cặp phim có độ tương đồng bằng 0 nhưng vẫn lưu số thực float64 | Chuyển sang cấu trúc SciPy Sparse CSR Matrix chỉ lưu phần tử khác 0, giảm còn 7.2 MB |

---

### 1.5. Lộ trình Triển khai Giai đoạn Tiếp theo (Next Sprint Roadmap)
1. **Hoàn thiện Power BI Service Gateway:** Cài đặt On-premises Data Gateway để thiết lập lịch làm mới tự động (Scheduled Refresh) từ tệp Parquet tầng Silver lên Power BI Service.
2. **Tích hợp Điều phối Toàn trình Dagster:** Thiết lập DAG pipeline tự động hóa quy trình Crawling -> Silver ETL -> Gold Features -> Retrain Model định kỳ theo lịch.
3. **Đóng gói Hệ thống Container Docker:** Xây dựng Dockerfile và docker-compose.yml đóng gói toàn bộ dịch vụ (Crawler, ETL, Flask API, MinIO) phục vụ nghiệm thu đồ án.

---

## CHƯƠNG II: BỐI CẢNH BÀI TOÁN VÀ CƠ SỞ THIẾT KẾ HỆ THỐNG
*(Toàn văn chi tiết xem trong tệp DOCX)*

## CHƯƠNG III: QUY TRÌNH VẬN HÀNH 5 LUỒNG DỮ LIỆU CHÍNH
*(Toàn văn chi tiết xem trong tệp DOCX)*

## CHƯƠNG IV: ĐÁNH GIÁ CHI TIẾT CÁC CÔNG NGHỆ CỐT LÕI
*(Toàn văn chi tiết xem trong tệp DOCX)*

---

## CHƯƠNG V: PHÂN TÍCH TOÁN HỌC VÀ CƠ CHẾ ÁP DỤNG CÁC MÔ HÌNH PHÂN TÍCH

### 5.1. Cơ chế Áp dụng Mô hình Gợi ý Phim theo Nội dung (Content-Based Filtering)

#### A. Kỹ thuật Xây dựng 'Metadata Soup' Có Gán Trọng số (Weighted Feature Aggregation)
Hệ thống kết hợp đa thuộc tính có gán trọng số nhân bản để định hướng ngữ nghĩa vector cho đạo diễn, diễn viên và thể loại:
$$\text{Soup}(m) = \text{Overview}(m) \cup (\text{Genres\_Clean} \times 2) \cup (\text{Director\_Clean} \times 3) \cup (\text{Top\_Cast\_Clean} \times 2) \cup (\text{Keywords\_Clean} \times 2) \quad (1)$$

#### B. Biểu diễn Không gian Vector bằng TF-IDF Dưới Tuyến tính (Sublinear TF-IDF)
Áp dụng thuật toán TF-IDF (Salton & Buckley, 1988) [1] với 20.000 đặc trưng từ vựng, n-gram (1,2) và biến đổi logarit dưới tuyến tính:
$$\text{TF}_{\text{sublinear}}(t, d) = 1 + \ln(\text{count}(t, d)) \quad \text{nếu } \text{count}(t, d) > 0, \text{ ngược lại bằng } 0 \quad (2)$$
$$\text{IDF}_{\text{smooth}}(t, D) = \ln\left(\frac{1 + |D|}{1 + |\{d \in D : t \in d\}|}\right) + 1 \quad (3)$$
Chuẩn hóa vector Euclidean theo chuẩn $L_2$:
$$\vec{v}_d = \frac{\vec{v}_d}{\|\vec{v}_d\|_2} = \frac{\vec{v}_d}{\sqrt{\sum_{t=1}^{V} (\text{TF-IDF}(t, d, D))^2}} \quad (4)$$

#### C. Độ tương đồng Cosine trên Không gian Vector (Cosine Similarity)
$$\text{CosineSimilarity}(\vec{u}, \vec{v}) = \frac{\vec{u} \cdot \vec{v}}{\|\vec{u}\|_2 \|\vec{v}\|_2} = \sum_{k=1}^{V} u_k \cdot v_k \quad (5)$$

#### D. Thuật toán Xếp hạng Tăng cường Chất lượng (Quality-Boosted Re-Ranking Heuristic)
$$\text{FinalScore}(m_i) = 0.80 \cdot \text{CosineSim}(\vec{v}_q, \vec{v}_i) + 0.15 \cdot \text{NormRating}(m_i) + 0.05 \cdot \text{NormPopularity}(m_i) \quad (6)$$
với $\text{NormRating}(m_i) = \text{clip}(\text{vote\_average} / 10.0, 0.0, 1.0)$ và $\text{NormPopularity}(m_i) = \text{clip}(\text{popularity} / 100.0, 0.0, 1.0)$.

#### E. Cấu trúc Dữ liệu Nén Ma trận Thưa CSR (Compressed Sparse Row Matrix)
Lưu trữ ma trận thưa $15.871 \times 20.000$ bằng SciPy CSR Matrix giúp giảm kích thước từ **2.4 GB** xuống **7.2 MB** (tiết kiệm 99.7% RAM) và giảm thời gian phản hồi truy vấn xuống **15.7 ms – 26.7 ms**.

---

### 5.2. Cơ chế Áp dụng Mô hình Phân tích Cảm xúc Khán giả (Sentiment Classifier)

#### A. Hàm Giả thuyết Logistic và Hàm Kích hoạt Sigmoid
$$z = w_0 + \sum_{j=1}^{d} (w_j \cdot x_j) = \vec{w}^T \vec{x} + b \quad (7)$$
$$P(y = 1 \mid \vec{x}) = \sigma(z) = \frac{1}{1 + e^{-z}} = \frac{e^z}{1 + e^z} \quad (8)$$

#### B. Kỹ thuật Cân bằng Trọng số Lớp (Balanced Class Weighting)
Phạt nghịch đảo tần suất lớp để xử lý hiện tượng mất cân bằng mẫu (King & Zeng, 2001) [3]:
$$W_c = \frac{N_{\text{total}}}{2 \times N_c} \quad (9)$$
$$\implies W_{\text{neg}} = \frac{11.619}{2 \times 2.577} \approx 2.25, \quad W_{\text{pos}} = \frac{11.619}{2 \times 9.042} \approx 0.64$$

#### C. Hàm Mất mát Binary Cross-Entropy Có Trọng số và Điều chuẩn L2
$$\mathcal{L}(\vec{w}, b) = -\frac{1}{N} \sum_{i=1}^{N} \left[ W_1 y_i \ln(\sigma(z_i)) + W_0 (1 - y_i) \ln(1 - \sigma(z_i)) \right] + \frac{1}{2C} \|\vec{w}\|_2^2 \quad (10)$$
Tối ưu hóa bằng thuật toán Quasi-Newton L-BFGS (Nocedal & Wright, 2006) [5] với tham số $C = 1.0$.

#### D. Các Chỉ số Thẩm định Khoa học (Evaluation Metrics)
$$\text{Precision} = \frac{TP}{TP + FP}, \quad \text{Recall} = \frac{TP}{TP + FN} \quad (11)$$
$$F_1 = 2 \cdot \frac{\text{Precision} \cdot \text{Recall}}{\text{Precision} + \text{Recall}}, \quad \text{Macro } F_1 = \frac{F_{1, \text{pos}} + F_{1, \text{neg}}}{2} \quad (12)$$
$$\text{ROC-AUC} = \int_{0}^{1} \text{TPR}(\text{FPR}^{-1}(t)) \, dt \quad (13)$$

---

### 5.3. Bảng Đối chiếu Công thức Toán học — Triển khai Mã nguồn — Trích dẫn Tham khảo

| Ký hiệu | Tên công thức toán học | Biểu thức tóm tắt | File & Hàm triển khai trong Code | Trích dẫn Tham khảo |
| :---: | :--- | :--- | :--- | :---: |
| **CT (1)** | Metadata Soup | $\text{Soup} = \text{Overview} \cup 2\text{Genres} \cup 3\text{Director} \cup 2\text{Cast}$ | `src/pipeline/build_gold.py`: `build_gold_features()` | Lops et al. (2011) [2] |
| **CT (2-4)** | Sublinear TF-IDF | $\text{TF} = 1+\ln(\text{count}), \text{IDF} = \ln((1+N)/(1+DF))+1$ | `src/models/train_recommendation.py`: `TfidfVectorizer()` | Salton & Buckley (1988) [1] |
| **CT (5-6)** | Cosine + Quality Boost | $\text{Score} = 0.80\text{Sim} + 0.15\text{Rating} + 0.05\text{Pop}$ | `src/models/train_recommendation.py`: `recommend()` | Pedregosa et al. (2011) [4] |
| **CT (7-8)** | Sigmoid Hypothesis | $P(y=1\mid x) = \sigma(\vec{w}^T \vec{x} + b) = 1 / (1 + e^{-z})$ | `src/models/train_sentiment.py`: `LogisticRegression()` | Hosmer et al. (2013) [3] |
| **CT (9)** | Balanced Class Weights | $W_c = N / (2 N_c) \implies W_{\text{neg}}=2.25, W_{\text{pos}}=0.64$ | `src/models/train_sentiment.py`: `class_weight='balanced'` | King & Zeng (2001) [3] |
| **CT (10-13)** | Weighted Loss & ROC-AUC | $\mathcal{L}(\vec{w}) + L_2; F_1 = 2PR/(P+R); \text{ROC-AUC}$ | `src/models/train_sentiment.py`: `train_sentiment_model()` | Nocedal & Wright (2006) [5] |

---

## CHƯƠNG VI: PHÂN TÍCH HẠN CHẾ KỸ THUẬT VÀ ĐỊNH HƯỚNG PHÁT TRIỂN

### 6.1. Hạn chế Xung đột Tựa đề (Title Collision) và Chuẩn hóa Định danh API
Kiểm toán thực tế trên 15.871 bản ghi phát hiện 524 tựa đề bị trùng lặp, tác động tới 1.115 phim (chiếm 7.03% kho dữ liệu). Hiện tượng xuất hiện do các bản phim làm lại (remake) hoặc phim đa quốc gia trùng tên tiếng Anh (ví dụ: 5 phim 'The Killer', 3 phim 'The Housemaid'). Tra cứu bằng chuỗi tựa đề thuần túy dẫn đến hiện tượng ghi đè chỉ mục (Overwriting Index Hazard). Khóa luận giải quyết triệt để bằng việc chuẩn hóa khóa chính movie_id duy nhất cho endpoint `/api/recommend/<int:movie_id>`, đồng thời dùng `/api/search` làm lớp phân giải ứng viên.

### 6.2. Giới hạn Ngữ nghĩa của Mô hình Tuyến tính TF-IDF / Logistic Regression
Mô hình phân loại cảm xúc đạt Accuracy 85.78% và ROC-AUC 0.8989 trên tập test độc lập, nhưng bộc lộ giới hạn trước các câu kiểm thử đối kháng phức tạp:
- **Mỉa mai ẩn dụ (Metaphorical Sarcasm)**: Các từ tích cực đơn lẻ lấn át cụm từ chê bai ẩn dụ.
- **Phủ định khoảng cách xa (Long-range Negation)**: Mô hình n-gram không bắc cầu cú pháp được các cụm từ như 'far from being a disappointment'.
- **Cảm xúc hỗn hợp (Mixed Sentiment)**: Mệnh đề chê mở đầu dễ lấn át kết luận khen ngợi.
*Định hướng*: Nâng cấp lên các mô hình ngôn ngữ ngữ cảnh sâu (Deep Contextual Transformers) như RoBERTa và PhoBERT.

### 6.3. Đánh đổi giữa Tương đồng Nội dung Thuần túy và Thiên kiến Vùng miền (Indie/Regional Bias)
Cơ chế tái xếp hạng ban đầu (0.80 Sim + 0.15 Rating + 0.05 Pop) vô tình tạo ra thiên kiến bất lợi cho điện ảnh bản địa và phim độc lập (ví dụ: 'The Furious 2026' của quốc tế vượt mặt 'Furies 2022 - Thanh Sói' của Việt Nam dù độ tương đồng nội dung thấp hơn). Hệ thống đã tinh chỉnh bộ trọng số an toàn sang 0.90 Sim + 0.08 Rating + 0.02 Pop, bảo đảm tính tương đồng kịch bản luôn đóng vai trò quyết định, đồng thời hỗ trợ song song hai chế độ `sort_by='final'` và `sort_by='similarity'` trên REST API.

### 6.4. Hiện tượng Mù Tông màu và Thể loại phụ trong Không gian Vector Từ vựng (Sub-genre Tone Blindness)
Thực nghiệm trên phim 'Interstellar' cho thấy phim hài Ý 'Holiday on Mars' bị xếp ở vị trí số 1 (Similarity 0.2675) do chia sẻ các từ khóa hiếm có IDF cao ('wormhole', 'black hole', 'time travel', 'space station'). Mô hình TF-IDF từ vựng bề mặt không phân biệt được tông màu chính kịch sinh tồn vũ trụ nghiêm túc với phim hài nhảm Giáng sinh. Đây là bằng chứng thực nghiệm quan trọng củng cố sự cần thiết phải ứng dụng Dense Embeddings (Sentence-Transformers) cho các nghiên cứu tiếp theo.

---

## CHƯƠNG VII: DANH MỤC TÀI LIỆU THAM KHẢO KHOA HỌC (REFERENCES)

- **[1]** Salton, G., & Buckley, C. (1988). *Term-weighting approaches in automatic text retrieval*. Information Processing & Management, 24(5), 513-523. DOI: 10.1016/0306-4573(88)90021-0.
- **[2]** Lops, P., De Gemmis, M., & Semeraro, G. (2011). *Content-based recommender systems: State of the art and trends*. In Recommender Systems Handbook (pp. 73-105). Springer, Boston, MA. DOI: 10.1007/978-0-387-85820-3_3.
- **[3]** Hosmer Jr, D. W., Lemeshow, S., & Sturdivant, R. X. (2013). *Applied Logistic Regression* (3rd ed.). John Wiley & Sons, Inc., Hoboken, NJ.
- **[4]** Pedregosa, F., Varoquaux, G., Gramfort, A., Michel, V., Thirion, B., Grisel, O., ... & Duchesnay, É. (2011). *Scikit-learn: Machine learning in Python*. Journal of Machine Learning Research, 12, 2825-2830.
- **[5]** Nocedal, J., & Wright, S. (2006). *Numerical Optimization* (2nd ed.). Springer Science & Business Media. (L-BFGS Algorithm, pp. 176-180).
- **[6]** Armbrust, M., Ghodsi, A., Xin, R., & Zaharia, M. (2021). *Lakehouse: A new generation of open platforms that unify data warehousing and advanced analytics*. In Proceedings of the 11th Conference on Innovative Data Systems Research (CIDR 2021).
- **[7]** Zaharia, M., Xin, R. S., Wendell, P., Das, T., Armbrust, M., Dave, A., ... & Stoica, I. (2016). *Apache Spark: A unified engine for big data processing*. Communications of the ACM, 59(11), 56-65. DOI: 10.1145/2934664.
- **[8]** Apache Arrow & Parquet Project. (2026). *Apache Parquet Format Specification*. Apache Software Foundation. URL: https://parquet.apache.org/.
- **[9]** The Movie Database (TMDb). (2026). *TMDb API v3 Documentation*. The Movie Database Organization. URL: https://developer.themoviedb.org/docs.
