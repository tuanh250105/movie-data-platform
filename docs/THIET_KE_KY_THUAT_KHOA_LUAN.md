# THIẾT KẾ KỸ THUẬT VÀ KẾT QUẢ THỰC NGHIỆM HỆ THỐNG DATA LAKEHOUSE & AI GỢI Ý ĐIỆN ẢNH

**Đề tài Khóa luận Tốt nghiệp:** Xây dựng Data Platform sử dụng mã nguồn mở phục vụ hệ thống gợi ý phim và phân tích cảm xúc  
**Sinh viên thực hiện:** Lê Trần Tuấn Anh (MSSV: 23133003)  
**Ngành:** Kỹ thuật Dữ liệu — Khoa Công nghệ Thông tin, Trường Đại học Sư phạm Kỹ thuật TP. Hồ Chí Minh  

---

## PHẦN I: THIẾT KẾ KIẾN TRÚC HỒ DỮ LIỆU MEDALLION VÀ DÒNG CHẢY DỮ LIỆU (DATA LINEAGE)

### 1.1. Tổng quan Kiến trúc Phân tầng Medallion Lakehouse

Hệ thống được thiết kế theo kiến trúc hồ dữ liệu hiện đại (Data Lakehouse) dựa trên nguyên lý Medallion Architecture gồm ba phân tầng kế thừa đơn hướng:
- **Tầng Bronze (Raw Layer)**: Lưu trữ trung thực dữ liệu gốc thu thập từ nguồn ngoài, hoạt động theo nguyên tắc ghi nối tiếp (Append-only) và kiểm soát cấu trúc (Schema Guard).
- **Tầng Silver (Cleaned & Standardized Layer)**: Dữ liệu được làm sạch, khử trùng lặp theo khóa chính, chuẩn hóa kiểu dữ liệu nguyên thủy, phẳng hóa các trường cấu trúc phức tạp (JSON) và nén thành các bảng Parquet.
- **Tầng Gold (Curated & Feature Store Layer)**: Dữ liệu được tổng hợp đa thuộc tính, chuẩn hóa phục vụ trực tiếp cho các mô hình học máy (Feature Store) và các bảng tổng hợp nghiệp vụ (Aggregated Marts).

### 1.2. Tầng Nạp Dữ liệu Thô (Bronze Ingestion Layer)

Module thu thập dữ liệu đặt tại `src/ingestion/tmdb_crawler.py` kết nối với TMDb REST API thông qua bộ điều hợp an toàn `src/ingestion/tmdb_client.py`:
1. **Cơ chế điều tiết lưu lượng (Rate Limiter)**: Thiết lập khoảng nghỉ an toàn $0.08$ giây giữa các request kết hợp cơ chế thử lại lu số mũ (Exponential Backoff) và phản hồi mã trạng thái HTTP 429 (`Retry-After`), đảm bảo không vi phạm chính sách của nhà cung cấp API.
2. **Cơ chế phân bổ ngân sách thời gian công bằng (Fair-Share Time Budgeting)**: Quá trình cào theo chế độ toàn diện (`--mode all`) chia đều giới hạn thời gian cho 5 phân luồng chính:
   - Thể loại chính thức (19 Movie Genres).
   - Từ khóa chủ đề chuyên sâu (11 Curated Thematic Keywords).
   - Đa dạng điện ảnh khu vực (10 Regional & World Cinema: Việt Nam, Hàn Quốc, Nhật Bản, Ấn Độ, Pháp, Tây Ban Nha, Trung Quốc, Đức, Ý, Thái Lan).
   - Các thời kỳ điện ảnh (Classics 1970-1989, Modern 1990-2009, Contemporary 2010-2026).
   - Luồng nền tảng (Popular, All-Time Classics, Weekly Trending, Hidden Gems, TV Series).
3. **Bộ lọc chất lượng 4 lớp và ngưỡng thích ứng vùng miền (Adaptive Regional Filters)**:
   - Phim Hollywood / tiếng Anh: Áp dụng điều kiện nghiêm ngặt (thời lượng $\ge 40$ phút và số lượt bình chọn $\ge 500$) để loại bỏ phim rác.
   - Phim điện ảnh khu vực / phi tiếng Anh: Áp dụng ngưỡng nới lỏng linh hoạt (thời lượng $\ge 30$ phút; số lượt bình chọn $\ge 3$ cho phim Việt Nam, $\ge 15$ cho Nhật Bản/Hàn Quốc/Ấn Độ, $\ge 20$ cho châu Âu) nhằm đảm bảo thu nạp đầy đủ các tác phẩm điện ảnh tiêu biểu mà không bị thiên kiến áp đảo bởi phim thương mại Mỹ.
4. **Cơ chế chống trùng lặp nối tiếp (Incremental Preloading)**: Khởi tạo bảng băm trong bộ nhớ (`seen_ids`) nạp toàn bộ mã định danh đã tồn tại trên đĩa, giúp kiểm tra trùng lặp với độ phức tạp $O(1)$.
5. **Kiểm soát cấu trúc bảng (Schema Guard)**: Hàm `append_dict_to_csv` thực hiện so khớp danh sách cột tiêu đề trước mỗi lượt ghi nối tiếp, lập tức từ chối và cảnh báo ngoại lệ nếu phát hiện trôi lệch lược đồ (Schema Drift).
6. **Thống kê hồ dữ liệu Bronze**: Tổng cộng **93.973 bản ghi thô** được bảo toàn trên 6 bảng dữ liệu, đồng bộ song song ở hai định dạng Parquet Snappy và CSV với các số liệu kích thước chính xác trên đĩa:
   - `movies_metadata`: 15.871 bản ghi, 21 cột (6.696,36 KB Parquet / 17.830,15 KB CSV).
   - `credits`: 15.871 bản ghi, 3 cột (19.557,09 KB Parquet / 66.394,05 KB CSV).
   - `keywords`: 15.871 bản ghi, 2 cột (1.994,31 KB Parquet / 6.475,51 KB CSV).
   - `links`: 15.871 bản ghi, 3 cột (314,78 KB Parquet / 339,32 KB CSV).
   - `ratings`: 15.871 bản ghi, 4 cột (142,71 KB Parquet / 402,49 KB CSV).
   - `reviews`: 14.618 bản ghi, 6 cột (13.832,02 KB Parquet / 21.591,35 KB CSV).
   - **Tổng dung lượng lưu trữ**: Parquet đạt 42.537,27 KB (~41,54 MB); CSV đạt 113.032,87 KB (~110,38 MB). Định dạng Parquet nén Snappy giúp tiết kiệm 62,37% dung lượng đĩa so với định dạng văn bản CSV thuần.
7. **Chiến lược Lưu trữ Song song CSV và Parquet (Dual-Storage Strategy)**:
   - **Vai trò định dạng CSV (Write-Optimized Storage)**: Tầng Bronze đóng vai trò vùng tiếp nhận nạp liệu thô liên tục (Raw Ingestion). Định dạng CSV dạng văn bản thuần được lựa chọn nhằm phục vụ cơ chế ghi nối tiếp đơn hướng (Append-only) với chi phí thấp nhất. Khi crawler thu thập từng mẻ dữ liệu hoặc khi endpoint Fast-Path kích hoạt cơ chế ghi vi mô (Slow-Path Micro-Ingestion), dữ liệu mới được nối trực tiếp vào cuối tệp mà không cần đọc toàn bộ bảng vào bộ nhớ RAM. CSV bảo toàn nguyên bản dữ liệu gốc, phục vụ đối soát và kiểm toán nguồn.
   - **Vai trò định dạng Parquet (Read-Optimized Mirror)**: Các tệp CSV thô chứa các trường văn bản và cấu trúc mảng JSON lồng nhau lớn (tiêu biểu như `credits.csv` dung lượng 66.394,05 KB). Việc phân tích cú pháp chuỗi CSV ở quy mô lớn tiêu tốn CPU và tiềm ẩn rủi ro lỗi định dạng ngắt dòng. Do đó, hệ thống bổ sung cơ chế đồng bộ tự động sang định dạng Parquet nén Snappy tại cuối mỗi phiên nạp hoặc khi kiểm toán qua `src/ingestion/validate_bronze.py`. Cấu trúc dạng cột (Columnar) của Parquet lưu sẵn lược đồ dữ liệu và thống kê khối, giúp tăng tốc độ đọc I/O từ 5 đến 10 lần khi nạp vào quy trình biến đổi tầng Silver.

### 1.3. Tầng Làm sạch và Chuẩn hóa (Silver Cleansing Layer)

Quy trình ETL tại `src/pipeline/transform_silver.py` chuyển đổi dữ liệu thô sang 4 bảng sạch đạt chuẩn phân tích:
1. **Khử trùng lặp bản ghi**: Loại bỏ toàn bộ các bản ghi trùng khóa chính (`drop_duplicates(subset=['id'])` cho phim và `subset=['review_id']` cho bài đánh giá), đạt tỷ lệ trùng lặp 0.0%.
2. **Ép kiểu dữ liệu và xử lý ngắt dòng**: Chuyển đổi định dạng ngày phát hành sang `YYYY-MM-DD`, ép kiểu số nguyên `Int64` cho ngân sách/doanh thu và số thực `Float64` cho điểm đánh giá. Chuẩn hóa biểu thức chính quy loại bỏ ký tự ngắt dòng bất thường (`\r\n`, `\n`) trong chuỗi tóm tắt kịch bản, ngăn ngừa lỗi tràn cột khi phân tích.
3. **Phẳng hóa cấu trúc JSON (JSON Flattening)**: Sử dụng hàm phân rã an toàn để bóc tách các mảng JSON lồng nhau thành các trường văn bản phân cách bởi dấu phẩy: `genres_clean`, `top_cast_clean` (tối đa 10 diễn viên chính), `director_clean`, `writers_producers_clean`, và `keywords_clean`.
4. **Làm sạch bài đánh giá**: Lọc bỏ các bài nhận xét rác dưới 10 từ, chuẩn hóa nhãn cảm xúc nhị phân (`positive` nếu điểm đánh giá $\ge 6.0$, ngược lại là `negative`).
5. **Ghi chú kiến trúc thực thi**: Thiết kế gốc của đề tài xây dựng module nguyên mẫu kết nối Apache Spark và Apache Iceberg (`src/pipeline/spark_session.py`) cho kịch bản cụm phân tán quy mô lớn. Trong phạm vi thực nghiệm môi trường cục bộ, toàn bộ pipeline được thực thi tối ưu hóa thông qua Pandas vector hóa kết hợp PyArrow nén Parquet Snappy, giúp loại bỏ hoàn toàn chi phí khởi động cụm máy ảo JVM mà vẫn đảm bảo tính toàn vẹn và cấu trúc bảng của hồ dữ liệu.

### 1.4. Tầng Đặc trưng và Tổng hợp (Gold Feature Store)

1. **Hợp nhất đa bảng (Multi-source Feature Merge)**: Script `src/pipeline/build_gold.py` thực hiện phép nối trái (Left Join) giữa `silver_movies`, `silver_credits` và `silver_keywords` theo khóa chính `id`.
2. **Quy mô Feature Store**: Bảng đặc trưng `gold_movies_features.parquet` chứa chính xác **15.871 bộ phim** và **21 thuộc tính**, dung lượng 15.633 KB, tỷ lệ rỗng của chuỗi đặc trưng đạt 0.0% (15.871/15.871 bản ghi có Metadata Soup hoàn chỉnh).
3. **Quản trị dòng chảy dữ liệu (Data Lineage & Audit)**: Mỗi tầng đều tự động xuất tệp kê khai siêu dữ liệu kiểm toán độc lập (`data/raw/bronze_manifest.json`, `data/silver/silver_manifest.json`, `data/gold/gold_manifest.json`), ghi nhận dấu thời gian, số lượng bản ghi, dung lượng tệp và kết quả kiểm thử toàn vẹn.

---

## PHẦN II: CƠ SỞ TOÁN HỌC VÀ THỰC NGHIỆM HAI MÔ HÌNH HỌC MÁY

### 2.1. Mô hình Gợi ý Phim theo Nội dung (Content-Based Recommendation Engine)

Mô hình được xây dựng dựa trên nguyên lý không gian vector (Vector Space Model) và độ tương đồng Cosine giữa các thuộc tính đặc trưng của tác phẩm điện ảnh:

#### A. Kỹ thuật Xây dựng 'Metadata Soup' Công thức V2 Tối ưu
Để nắm bắt toàn diện phong cách điện ảnh, kịch bản và đội ngũ sản xuất, thuật toán áp dụng cơ chế nhân bản có trọng số (Weighted Repetition Heuristic):
$$\text{Soup}(m) = (\text{Overview} \times 2) \cup (\text{Genres} \times 2) \cup (\text{Keywords} \times 3) \cup (\text{Director} \times 2) \cup \text{Top\_Cast} \cup \text{Writers\_Producers} \quad (1)$$

Trong đó:
- `Overview`: Nhân bản 2 lần nhằm định hình bối cảnh, tình huống truyện và chủ đề chính kịch bản.
- `Genres_Clean`: Nhân bản 2 lần để giữ vững định hướng thể loại điện ảnh cốt lõi.
- `Keywords_Clean`: Nhân bản 3 lần nhằm gia tăng trọng số cho các từ khóa mô-típ kịch bản chi tiết và phong cách nghệ thuật.
- `Director_Clean`: Nhân bản 2 lần (giảm từ hệ số 3 ban đầu) nhằm cân bằng ảnh hưởng của tác giả, loại bỏ hiện tượng độc quyền đạo diễn.
- `Top_Cast_Clean` và `Writers_Producers_Clean`: Trọng số 1 lần.

#### B. Biểu diễn Không gian Vector bằng TF-IDF Dưới Tuyến tính
Mô hình sử dụng `TfidfVectorizer` với 20.000 đặc trưng từ vựng, n-gram dải $(1, 2)$ và tần suất từ dưới tuyến tính (Sublinear TF Scaling):
$$\text{TF}_{\text{sublinear}}(t, d) = 1 + \ln(\text{count}(t, d)) \quad \text{khi } \text{count}(t, d) > 0 \quad (2)$$
$$\text{IDF}_{\text{smooth}}(t, D) = \ln\left(\frac{1 + |D|}{1 + |\{d \in D : t \in d\}|}\right) + 1 \quad (3)$$
Vector đặc trưng của từng bộ phim $\mathbf{v}_d$ được chuẩn hóa Euclidean theo chuẩn $L_2$:
$$\mathbf{v}_d = \frac{\mathbf{v}_d}{\|\mathbf{v}_d\|_2} = \frac{\mathbf{v}_d}{\sqrt{\sum_{t=1}^{V} (\text{TF-IDF}(t, d, D))^2}} \quad (4)$$

#### C. Tối ưu hóa Bộ nhớ với Ma trận Thưa SciPy CSR Matrix
Ma trận đặc trưng kích thước $(15.871 \times 20.000)$ được lưu trữ dưới cấu trúc nén Compressed Sparse Row (CSR Matrix) gồm ba mảng `data`, `indices`, `indptr`. Định dạng này chỉ tiêu tốn **7,50 MB RAM** (thay vì 2,4 GB nếu dùng ma trận dày đặc Dense Float64), cho phép thực hiện phép nhân vô hướng $\mathbf{v}_{\text{query}} \cdot \mathbf{M}^T$ trên toàn bộ 15.871 phim với độ trễ chỉ từ **15,7 đến 28,5 mili-giây**, đáp ứng hoàn hảo yêu cầu phục vụ thời gian thực.

#### D. Thuật toán Tái xếp hạng Tăng cường Chất lượng (Quality Re-ranking)
Nhằm ngăn ngừa việc gợi ý các bộ phim chất lượng kém hoặc phim rác có nội dung trùng từ khóa, hệ thống áp dụng hàm tái xếp hạng đa mục tiêu với bộ trọng số an toàn mới:
$$\text{FinalScore}(m_i) = 0,90 \cdot \text{CosineSim}(\mathbf{v}_q, \mathbf{v}_i) + 0,08 \cdot \text{NormRating}(m_i) + 0,02 \cdot \text{NormPop}(m_i) \quad (5)$$

Trong đó:
- $\text{NormRating}(m_i) = \text{clip}\left(\frac{\text{vote\_average}}{10.0}, 0.0, 1.0\right)$
- $\text{NormPop}(m_i) = \text{clip}\left(\frac{\text{popularity}}{100.0}, 0.0, 1.0\right)$
Hệ thống hỗ trợ song song hai chế độ: `sort_by='final'` (kết hợp chất lượng) và `sort_by='similarity'` (100% tương đồng nội dung thuần túy).

---

### 2.2. Mô hình Phân tích Cảm xúc Bài nhận xét Khán giả (Sentiment Analysis Classifier)

#### A. Kiến trúc Mô hình Tuyến tính và Hàm Sigmoid
Văn bản bài đánh giá được biến đổi qua bộ vector hóa TF-IDF (10.000 đặc trưng, n-gram $(1, 2)$, loại bỏ stopwords tiếng Anh) và đưa vào bộ phân loại hồi quy Logistic:
$$z = \mathbf{w}^T \mathbf{x} + b \quad (6)$$
$$P(y = 1 \mid \mathbf{x}) = \sigma(z) = \frac{1}{1 + e^{-z}} \quad (7)$$

#### B. Cơ chế Cân bằng Trọng số Tổn thất Nghịch đảo Tần suất Lớp
Tập dữ liệu sạch gồm 14.524 bài đánh giá có phân bố tự nhiên mất cân bằng: 11.305 bài tích cực (77,8%) và 3.219 bài tiêu cực (22,2%), tương ứng tỷ lệ lệch xấp xỉ $3,5 : 1$. Để tránh việc mô hình bị thiên lệch về lớp đa số, thuật toán áp dụng cơ chế cân bằng trọng số tổn thất (`class_weight='balanced'`):
$$W_c = \frac{N_{\text{total}}}{2 \times N_c} \quad (8)$$
$$\implies W_{\text{neg}} = \frac{11.619}{2 \times 2.577} \approx 2,254, \quad W_{\text{pos}} = \frac{11.619}{2 \times 9.042} \approx 0,642$$

Hàm mất mát Binary Cross-Entropy có trọng số kết hợp điều chuẩn $L_2$ được tối ưu hóa bằng giải thuật Quasi-Newton L-BFGS:
$$\mathcal{L}(\mathbf{w}, b) = -\frac{1}{N} \sum_{i=1}^{N} \left[ W_1 y_i \ln(\sigma(z_i)) + W_0 (1 - y_i) \ln(1 - \sigma(z_i)) \right] + \frac{1}{2C} \|\mathbf{w}\|_2^2 \quad (9)$$

#### C. Kết quả Nghiệm thu Định lượng trên Tập Kiểm thử Độc lập (2.905 Mẫu Test)

| Chỉ số đo lường | Giá trị đạt được | Nhận xét chuyên môn |
| :--- | :---: | :--- |
| **Accuracy (Độ chính xác tổng thể)** | **85,78%** | Đo lường trên 2.905 bài đánh giá chưa từng thấy trong huấn luyện |
| **Balanced Accuracy** | **81,93%** | Trung bình cộng độ nhạy giữa 2 lớp, phản ánh năng lực phân loại thực chất |
| **Macro F1-Score** | **80,37%** | Trung bình không trọng số F1 giữa lớp tích cực và lớp tiêu cực |
| **Weighted F1-Score** | **86,11%** | F1 có tính đến tỷ lệ phân bố mẫu tự nhiên |
| **ROC-AUC Score** | **0,8989** | Khả năng phân tách ngưỡng xác suất tiệm cận mức xuất sắc 0.90 |

**Chi tiết hiệu năng từng lớp trên tập kiểm thử:**
- **Lớp Tiêu cực (Negative - thiểu số, 644 mẫu test)**: Precision = 0,6571; **Recall = 0,7500** (phát hiện chính xác 483 / 644 bài chê bai); F1-Score = 0,7005.
- **Lớp Tích cực (Positive - đa số, 2.261 mẫu test)**: Precision = 0,9258; Recall = 0,8885 (bắt đúng 2.009 / 2.261 bài khen ngợi); F1-Score = 0,9068.
- **Ma trận nhầm lẫn (Confusion Matrix)**: True Negative = 483; False Positive = 161; False Negative = 252; True Positive = 2.009.
- **Dung lượng tệp mô hình**: Chỉ 187 KB đĩa cứng, tốc độ suy luận dưới 8 mili-giây.

---

### 2.3. Bốn Phát hiện Giới hạn Kỹ thuật Chuyên sâu (Technical Limitations)

Quá trình kiểm thử tải nặng (stress-test) và kiểm toán hệ thống đã phát hiện 4 hạn chế mang tính khoa học sâu sắc:

#### 1. Xung đột tựa đề (Title Collision) và Kiến trúc Chuẩn hóa Khóa chính
Kiểm toán trên 15.871 bản ghi phát hiện **524 tựa đề bị trùng lặp**, tác động đến **1.115 bộ phim** (chiếm 7,03% hồ dữ liệu). Hiện tượng này xuất hiện do phim làm lại (remake), phim chuyển thể nhiều thời kỳ hoặc phim đa quốc gia trùng tên tiếng Anh (ví dụ: 5 phim *The Killer*, 5 phim *Gold*, 3 phim *The Housemaid*). Tra cứu bằng chuỗi tên phim thuần túy gây ra lỗi ghi đè chỉ mục (Overwriting Index Hazard), ví dụ bản phim *Parasite* 1982 từng ghi đè bản năm 2019 của Bong Joon-ho. Khóa luận giải quyết triệt để bằng việc chuẩn hóa khóa chính số nguyên `movie_id` duy nhất cho endpoint gợi ý, đồng thời tách riêng endpoint tìm kiếm làm lớp phân giải ứng viên.

#### 2. Giới hạn Ngữ nghĩa của Mô hình n-gram Tuyến tính trước Ngữ cảnh Phức tạp
Dù đạt độ chính xác 85,78% trên văn phong tự nhiên, mô hình cảm xúc giảm độ chính xác xuống 50% khi đối mặt với 10 câu kiểm thử đối kháng:
- **Mỉa mai ẩn dụ (Metaphorical Sarcasm)**: Câu `"Truly an unforgettable experience, I could not stop looking at my watch every five minutes"` bị đoán nhầm sang Tích cực ($P = 0,6738$) vì các từ đơn mang trọng số dương cao (`unforgettable`, `experience`) lấn át ẩn dụ chê bai không có trong từ điển tiêu cực.
- **Phủ định khoảng cách xa (Long-range Negation)**: Câu `"Not at all what I expected, and far from being a disappointment"` bị đoán nhầm sang Tiêu cực ($P = 0,8631$) do mô hình n-gram $(1, 2)$ không thể bắc cầu cú pháp từ `far from` tới `disappointment`.
- **Cảm xúc hỗn hợp (Mixed Sentiment)**: Trong cấu trúc câu chuyển hướng "nhưng", mệnh đề chê bai mở đầu dễ lấn át nhận định khen ngợi ở phần kết.
*Định hướng*: Khóa luận đề xuất nâng cấp lên mô hình Transformer ngữ cảnh sâu như RoBERTa và PhoBERT cho các nghiên cứu tiếp theo.

#### 3. Sự Đánh Đổi giữa Tương đồng Nội dung và Thiên kiến Phổ biến Vùng miền (Indie/Regional Bias)
Khi áp dụng tỷ lệ tái xếp hạng ban đầu ($0,80 \text{ Sim} + 0,15 \text{ Rating} + 0,05 \text{ Pop}$), hệ thống đã vô tình tái tạo lại chính thiên kiến ưu tiên Hollywood mà tầng Ingestion đã cố gắng khắc phục. Ví dụ: Khi truy vấn phim Việt Nam *Furie (Hai Phượng)*, bộ phim quốc tế *The Furious (2026)* dù tương đồng nội dung thấp hơn ($0,1730$) nhưng nhờ độ thịnh hành cao ($\text{popularity} = 75,15$) đã vượt qua *Furies (Thanh Sói - 2022)* ($0,2374$, $\text{popularity} = 2,19$) để chiếm vị trí số 1. Hệ thống đã xử lý dứt điểm bằng việc tinh chỉnh bộ trọng số an toàn sang $0,90 \text{ Sim} + 0,08 \text{ Rating} + 0,02 \text{ Pop}$, giúp *Thanh Sói* giữ vững vị trí số 1 tuyệt đối ($0,2701 > 0,2359$).

#### 4. Hiện tượng Mù Tông màu và Thể loại phụ trong Không gian Vector Từ vựng (Sub-genre Tone Blindness)
Khi truy vấn phim *Interstellar (2014)*, bộ phim hài Giáng sinh của Ý *Holiday on Mars (2020)* bị xếp ở vị trí số 1 (Similarity đạt $0,2675$, cao hơn cả các phim khoa học viễn tưởng nghiêm túc như *Passengers* hay *The Expanse*). Nguyên nhân do cả hai bộ phim chia sẻ các từ khóa hiếm có giá trị IDF rất cao (`wormhole`, `black hole`, `time travel`, `space station`) và thể loại `science fiction`. Mô hình TF-IDF từ vựng bề mặt không phân biệt được tông màu chính kịch sinh tồn vũ trụ nghiêm túc với phim hài nhảm. Đây là minh chứng thực nghiệm khẳng định sự cần thiết phải ứng dụng Dense Embeddings (Sentence-Transformers) để mã hóa sắc thái thể loại phụ trong tương lai.

---

## PHẦN III: ĐẶC TẢ KỸ THUẬT TẦNG PHỤC VỤ (SERVING SPECIFICATION)

### 3.1. Thiết Kế Hệ Thống REST API Backend (`src/serving/app.py`)

Tầng Serving được hiện thực hóa bằng Flask Micro-framework, tích hợp `flask_cors.CORS` cho phép kết nối an toàn từ các ứng dụng frontend hiện đại:

1. **Endpoint Giám sát Sức khỏe (`GET /api/health`)**:
   - Trả về mã trạng thái HTTP 200, thời gian hoạt động liên tục (uptime), quy mô kho dữ liệu (15.871 phim), không gian đặc trưng (20.000 chiều) và trạng thái cơ chế Fast-Path.
2. **Endpoint Tìm kiếm và Phân giải Ứng viên (`GET /api/search?q=<query>&limit=<n>`)**:
   - Tra cứu trong bảng chỉ mục RAM, sắp xếp các ứng viên theo `vote_count` giảm dần để người dùng chọn chính xác bộ phim mục tiêu.
   - Trả về HTTP 400 nếu tham số `q` bị bỏ trống.
   - Tích hợp bảo vệ Fast-Path: Giới hạn tối đa 10 lượt gọi mỗi phút (Rate Limiting) và timeout 5.0 giây.
3. **Endpoint Gợi ý Phim theo Khóa chính Duy nhất (`GET /api/recommend/<int:movie_id>?top_k=<k>&sort_by=<mode>`)**:
   - Tiếp nhận `movie_id` kiểu số nguyên, loại bỏ 100% rủi ro Title Collision.
   - Trả về mã lỗi HTTP 404 chuẩn REST kèm cấu trúc JSON thông báo nếu mã phim không tồn tại trong kho đặc trưng.
   - Hỗ trợ tham số `sort_by='final'` (mặc định) và `sort_by='similarity'`.
   - Độ trễ tính toán Cosine trên ma trận thưa đạt dưới 30 mili-giây.
4. **Endpoint Phân tích Cảm xúc Bài nhận xét (`POST /api/sentiment`)**:
   - Tiếp nhận JSON `{"review_text": "..."}`.
   - Trả về nhãn dự báo, xác suất chi tiết và độ trễ suy luận.
   - Tích hợp cơ chế bảo vệ độ tin cậy (Confidence Guard): Khi biên xác suất $|P_{\text{pos}} - P_{\text{neg}}| < 0,20$, API tự động bổ sung cờ `"confidence": "low"` kèm thông điệp cảnh báo để giao diện người dùng hiển thị khuyến cáo cho người xem.

### 3.2. Kiến Trúc Luồng Kép Phục vụ (Dual-Path Serving Architecture)

Khi người dùng tìm kiếm một bộ phim chưa có trong kho dữ liệu 15.871 bản ghi tĩnh (Cache Miss):
- **Nhánh Nhanh (Fast-Path Serving)**: Gọi trực tiếp TMDb API, bóc tách nhanh siêu dữ liệu và trả kết quả JSON về giao diện người dùng trong thời gian dưới 1 giây.
- **Nhánh Chậm (Slow-Path Micro-Ingestion)**: Kiểm tra lược đồ Schema Guard và ghi nối tiếp bản ghi mới vào cuối tầng Bronze (`movies_metadata.csv` và `reviews.csv`), sẵn sàng cho chu kỳ huấn luyện lại tiếp theo.

### 3.3. Cơ Chế Khởi Động Ấm Động Cơ Suy Luận (Engine Warmup)

Nhằm triệt tiêu hiện tượng trễ khởi động lạnh (Cold-Start Overhead 912 ms do thư viện BLAS / OpenMP khởi tạo luồng ở lần gọi đầu tiên), hệ thống tự động kích hoạt một lượt suy luận thử nghiệm ngay tại thời điểm khởi động server:
```python
# Warmup Inference Engines at Server Startup
_ = sentiment_pipeline.predict_proba(["warmup review sentence"])
_ = recommender.recommend(int(df_inference.iloc[0]["id"]), top_k=1)
```
Sau khi được làm nóng, mọi truy vấn từ client bên ngoài (kể cả lượt gọi đầu tiên) đều đạt độ trễ suy luận ổn định từ **4 đến 8 mili-giây**.

### 3.4. Cam Kết Mức Dịch Vụ và Ranh Giới Độ Trễ (SLA Benchmarks)

Dựa trên thực nghiệm kiểm thử 11 kịch bản khói, ranh giới thời gian phản hồi toàn trình (End-to-End Latency) của hệ thống được xác lập rõ ràng:
- **Tra cứu Nội bộ (Cache Hit tại /api/search)**: **20 – 50 mili-giây**.
- **Tính toán Gợi ý (/api/recommend)**: **25 – 48 mili-giây**.
- **Suy luận Cảm xúc (/api/sentiment)**: **4 – 8 mili-giây**.
- **Fast-Path Thành công (Tìm thấy trên TMDb)**: **400 – 800 mili-giây**.
- **Fast-Path Trượt kép (Không tồn tại cả phim lẻ lẫn phim bộ)**: **1,8 – 2,2 giây** (do phải thực hiện 2 vòng gọi mạng tuần tự qua internet kèm khoảng nghỉ của Rate Limiter an toàn).

---

*Tài liệu kỹ thuật này được đúc kết từ toàn bộ mã nguồn thực thi và số liệu nghiệm thu độc lập của dự án.*
