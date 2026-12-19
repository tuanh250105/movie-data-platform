# Hạn chế Hệ thống & Phạm vi Thực nghiệm (Trung thực & Định lượng)

Tài liệu này tổng hợp đầy đủ các giới hạn đã được kiểm chứng định lượng của **Movie and TV Show Data Lakehouse Platform (v2)** nhằm đảm bảo tính minh bạch học thuật và định hướng phát triển.

---

## 1. Mô hình Phân tích Cảm xúc (Sentiment Analysis — Biến thể B)

- **Phủ định và mỉa mai**: Dù Biến thể B (giữ lại 11 từ phủ định + loại nhãn không đáng tin khỏi train) đạt **Macro F1 80,40%**, **ROC-AUC 0,9061** trên tập test sạch (`2.704` mẫu) và **CV 5×3 Macro F1 0,8042 ± 0,0080**, mô hình tuyến tính TF-IDF + Logistic Regression vẫn chỉ đạt **7/20** trên bộ 20 câu phủ định ngắn đơn giản (`tests/negation_suite_20.json`) và **3/7** trên 7 kịch bản khó (`tests/sentiment_scenarios.json`). Việc giữ từ phủ định sửa được lỗi câu phủ định âm nhưng làm dịch chuyển lỗi sang câu phủ định dương ngắn (dưới 10 từ), và mô hình không hiểu được mỉa mai ẩn dụ hay phủ định khoảng cách xa. Serving API đã bổ sung cảnh báo tự động cho văn bản `< 10 từ` và độ tin cậy thấp (`< 65%`).
- **Nhãn suy từ điểm số**: Nhãn cảm xúc suy từ ngưỡng `rating >= 6,0` trên bài đánh giá TMDb; có **1.074** bài thiếu điểm (`unlabeled`) được tách riêng khỏi tập huấn luyện. Ngoài ra, phân hoạch train/test hiện chia phân tầng theo bài đánh giá chứ chưa nhóm theo `movie_id`.

---

## 2. Hệ thống Gợi ý & Đánh giá Ngoại tuyến MovieLens

- **Chưa triển khai Lọc Cộng tác (Collaborative Filtering)**: Hệ thống gợi ý cá nhân hóa (`/api/recommend/personal`) sử dụng phương pháp **lai nội dung + hồ sơ vị người dùng** (trung bình có trọng số vector TF-IDF của các phim người dùng đã thích/không thích). Với người dùng mới (cold start), hệ thống rơi về danh sách phim đánh giá cao. Khi chưa có đủ dữ liệu tương tác người dùng thật quy mô lớn, hệ thống **chưa** huấn luyện mô hình lọc cộng tác (ALS / Matrix Factorization / Neural CF).
- **Sai lệch phần giao MovieLens (Intersection Bias), Khác loại bài toán & Đánh đổi Chính xác–Độ phủ**:
  - Bộ đánh giá ngoại tuyến (`src/models/evaluate_recommender_movielens.py` và `src/models/evaluate_phase10_benchmarks.py`, đăng ký giao thức trước tại `docs/eval_protocols_phase10.md`) nối MovieLens `ml-latest-small` (chỉ có 5 tệp cơ bản, không có Tag Genome) với danh mục TMDb qua `tmdbId`, khớp **5.005 / 9.724** phim (**51,47%**) và **82.247 / 100.836** lượt đánh giá (**81,57%**) trên **600** người dùng đủ điều kiện.
  - **Định nghĩa rõ hai baseline phổ biến**:
    1. `most_popular`: xếp hạng theo `vote_count` tích lũy trên ảnh chụp TMDb hiện tại (`NDCG@10 = 0,0392 [0,0320, 0,0475]`, độ phủ `0,76%`).
    2. `most_popular_train_only`: xếp hạng theo số lượt đánh giá **chỉ trong tập train MovieLens** (100% không rò rỉ thời gian: `NDCG@10 = 0,0727 [0,0623, 0,0836]`, `HR@10 = 0,3300`, độ phủ `1,10%`).
  - **Bản đang chạy `0,90/0,08/0,02` kém `most_popular_train_only` trong thiết lập không rò rỉ**: Cả gợi ý theo 1 phim (`tfidf_hybrid_090_008_002`: `NDCG@10 = 0,0173`, `HR@10 = 0,1117` — khác loại bài toán *"phim tương tự"* vs *"phim kế tiếp"*) lẫn cá nhân hóa (`profile_090_008_002_leak_free`: `NDCG@10 = 0,0385 [0,0318, 0,0454]`, độ phủ `21,26%`) đều thấp hơn `most_popular_train_only` (`0,0727`) khoảng một nửa.
  - **Đường đánh đổi chính xác–độ phủ (Accuracy–Coverage Tradeoff)**: Trong phép thử không rò rỉ, cấu hình `profile_hybrid_leak_free` (`0,60/0,20/0,20`) đạt `NDCG@10 = 0,0841 [0,0730, 0,0947]` — chỉ cao hơn `most_popular_train_only` khoảng `+0,0114 [0,0022, 0,0208]` ở `K=10` (có ý nghĩa ở `K=10/20`, **CI chứa `0` ở `K=5`**), đổi lại độ phủ danh mục rớt từ `21,26%` xuống `3,94%`. Hơn nữa, cấu hình này dùng độ phổ biến từ tập train MovieLens — **tín hiệu mà sản phẩm thật chưa có** — nên không thể đưa nguyên trạng vào production. Thử nghiệm ablation với tín hiệu TMDb có sẵn (`log1p(vote_count)` + Bayesian `vote_average`, trọng số `0,50/0,25/0,25`) đạt `NDCG@10 = 0,0710 [0,0613, 0,0815]` (tương đương `most_popular_train_only`, chênh `-0,0017 [-0,0138, 0,0094]`, vẫn còn nguy cơ rò rỉ do `vote_count` tích lũy đến hiện tại).
  - **Mốc tham chiếu Lọc Cộng tác (Item-kNN, chỉ để so sánh học thuật)**: Trên cùng phân hoạch train-only, `item_knn_user_cf` (`shrink=0, k=all`) đạt `NDCG@10 = 0,0870 [0,0760, 0,0981]`, `HR@10 = 0,3967`, độ phủ `10,57%` — cao hơn `tfidf_user_profile_pure_cosine` (`0,0292`) tới `+0,0578 [0,0456, 0,0701]`, và ở bài toán item-to-item Co-Liked, `item_knn_last_item` (`0,0433`) cao hơn `tfidf_hybrid_090_008_002` (`0,0173`) là `+0,0260 [0,0173, 0,0348]`.
  - **Quyết định trọng số & lộ trình**: Cả hai endpoint production thống nhất giữ **`0,90 / 0,08 / 0,02`** (khớp baseline v1.0, không tuyên bố chính xác hơn baseline phổ biến). Hướng cải thiện thực tế là thu thập phản hồi của chính người dùng sản phẩm (`feedback`/`impressions` trong SQLite) để xây dựng thước phổ biến nội bộ không rò rỉ rồi đánh giá lại trọng số.
- **Mù tông màu ở gợi ý thuần nội dung**: Ở chế độ gợi ý theo một phim đơn lẻ (`/api/recommend/<id>`), trùng lặp từ khóa bề mặt vẫn có thể kéo theo phim khác tông màu (ví dụ *Interstellar* hoặc *Inception* có thể kéo theo phim hoạt hình cùng chủ đề vũ trụ/giấc mơ).
- **Bão hòa chuẩn hóa `popularity/100`**: Có **136** phim (**0,86%** danh mục) có `popularity >= 100,0` bị cắt trần tại `1,0`.

---

## 3. Chất lượng Dữ liệu & Trùng lặp Tựa đề

- **Định nghĩa đếm trùng tựa đề** (tính tự động trong `docs/build_facts.py` trên **15.871** phim):
  - **Khớp chính xác phân biệt chữ hoa/thường sau khi cắt khoảng trắng** (`title.str.strip()`): **520** tựa đề bị trùng, ảnh hưởng **1.105** bộ phim (**6,96%**).
  - **Không phân biệt chữ hoa/thường** (`title.str.strip().str.lower()`): **555** tựa đề bị trùng, ảnh hưởng **1.178** bộ phim (**7,42%**).
  - Hệ thống xử lý an toàn bằng cách tra cứu và gợi ý qua khóa chính duy nhất `movieId` (`Int64`).
- **Thiếu từ khóa (`keywords_clean`)**: **1.128** phim (**7,11%**) có `keywords_clean` rỗng do nguồn TMDb chưa gắn thẻ từ khóa; các phim này vẫn có `metadata_soup` hợp lệ nhờ `overview`, `genres` và `credits` (tỷ lệ rỗng `metadata_soup = 0,0%`).
- **Bảng di sản `links.csv` & `ratings.csv`**: Là dữ liệu giả lập tương thích lược đồ MovieLens (`userId=1`), không được sử dụng trong tầng Silver, Gold hay mô hình ML.

---

## 4. Vận hành & Hạ tầng

- **Phim mới từ Fast-Path (`NOT_IN_MODEL_YET`)**: Khi bật Fast-Path ghi dữ liệu, phim mới cào tức thời được upsert ACID vào Bronze Delta/CSV và trả về cờ `recommendable: false`; phim chỉ tham gia ma trận TF-IDF sau lần chạy `src/pipeline/refresh_pipeline.py` tiếp theo + hot reload.
- **Định hướng mở rộng cụm phân tán**: `docs/future/spark_session.py` chỉ là cấu hình tham khảo cho PySpark/Iceberg khi dữ liệu vượt quy mô máy đơn; luồng v2 sử dụng **DuckDB + Delta Lake (`deltalake`) + Pandas/PyArrow** phù hợp hoàn toàn với tập dữ liệu ~110 MB.
- **Làm mới dữ liệu trên GitHub-hosted runner**: Vì `data/` nằm ngoài git, `.github/workflows/refresh.yml` chỉ là kiểm tra sức khỏe CLI/Registry mẫu; để tự động cập nhật dữ liệu định kỳ thật cần chạy `src/pipeline/refresh_pipeline.py` trên máy chủ tự quản có lưu `data/`, `TMDB_API_KEY` và quyền truy cập nội bộ `/api/admin/reload`.
- **SQLite cho bản demo**: Lưu trữ người dùng hiện dùng SQLite (1 tệp bền qua Docker volume); khi cần triển khai nhiều node API song song, cần chuyển sang PostgreSQL (lược đồ SQL đã thiết kế tương thích).
