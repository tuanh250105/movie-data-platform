# Hạn chế Hệ thống & Phạm vi Thực nghiệm (Trung thực & Định lượng)

Tài liệu này tổng hợp đầy đủ các giới hạn đã được kiểm chứng định lượng của **Movie and TV Show Data Lakehouse Platform (v2)** nhằm đảm bảo tính minh bạch học thuật và định hướng phát triển.

---

## 1. Mô hình Phân tích Cảm xúc (Sentiment Analysis — Biến thể B)

- **Phủ định và mỉa mai**: Dù Biến thể B (giữ lại 11 từ phủ định + loại nhãn không đáng tin khỏi train) đạt **Macro F1 80,40%**, **ROC-AUC 0,9061** trên tập test sạch (`2.704` mẫu) và **CV 5×3 Macro F1 0,8042 ± 0,0080**, mô hình tuyến tính TF-IDF + Logistic Regression vẫn chỉ đạt **7/20** trên bộ 20 câu phủ định ngắn đơn giản (`tests/negation_suite_20.json`) và **3/7** trên 7 kịch bản khó (`tests/sentiment_scenarios.json`). Việc giữ từ phủ định sửa được lỗi câu phủ định âm nhưng làm dịch chuyển lỗi sang câu phủ định dương ngắn (dưới 10 từ), và mô hình không hiểu được mỉa mai ẩn dụ hay phủ định khoảng cách xa. Serving API đã bổ sung cảnh báo tự động cho văn bản `< 10 từ` và độ tin cậy thấp (`margin = |P_pos - P_neg| < 0,20`, tương đương xác suất lớn nhất `< 60%`).
- **Nhãn suy từ điểm số**: Nhãn cảm xúc suy từ ngưỡng `rating >= 6,0` trên bài đánh giá TMDb; có **1.074** bài thiếu điểm (`unlabeled`) được tách riêng khỏi tập huấn luyện. Ngoài ra, phân hoạch train/test hiện chia phân tầng theo bài đánh giá chứ chưa nhóm theo `movie_id`.

---

## 2. Hệ thống Gợi ý & Đánh giá Ngoại tuyến MovieLens

- **Chưa triển khai Lọc Cộng tác (Collaborative Filtering)**: Hệ thống gợi ý cá nhân hóa (`/api/recommend/personal`) sử dụng phương pháp **lai nội dung + hồ sơ vị người dùng** (trung bình có trọng số vector TF-IDF của các phim người dùng đã thích/không thích). Với người dùng mới (cold start), hệ thống rơi về danh sách phim đánh giá cao. Khi chưa có đủ dữ liệu tương tác người dùng thật quy mô lớn, hệ thống **chưa** huấn luyện mô hình lọc cộng tác (ALS / Matrix Factorization / Neural CF).
- **Sai lệch phần giao MovieLens (Intersection Bias), Khác loại bài toán & Đánh đổi Chính xác–Độ phủ**:
  - Bộ đánh giá ngoại tuyến (`src/models/evaluate_recommender_movielens.py` và `src/models/evaluate_phase10_benchmarks.py`, đăng ký giao thức trước tại `docs/eval_protocols_phase10.md`) nối MovieLens `ml-latest-small` (chỉ có 5 tệp cơ bản, không có Tag Genome) với danh mục TMDb qua `tmdbId`, **đã loại bỏ 20 ID thuộc `media_type='tv'` bị trùng số với `tmdbId` phim điện ảnh** (khớp sạch **4.985 / 9.724** phim = **51,26%** và **82.166 / 100.836** lượt đánh giá = **81,48%** trên **600** người dùng đủ điều kiện).
  - **Định nghĩa rõ hai baseline phổ biến**:
    1. `most_popular`: xếp hạng theo `vote_count` tích lũy trên ảnh chụp TMDb hiện tại (`NDCG@10 = 0,0392 [0,0320, 0,0475]`, độ phủ `0,76%`).
    2. `most_popular_train_only`: xếp hạng theo số lượt đánh giá **chỉ trong tập train MovieLens** (100% không rò rỉ thời gian; nguồn chuẩn `recsys_eval.json`: `NDCG@10 = 0,0729 [0,0628, 0,0838]`, `HR@10 = 0,3317 [0,2917, 0,3733]`, độ phủ `1,10%`).
  - **Bản đang chạy `0,90/0,08/0,02` kém `most_popular_train_only` trong thiết lập không rò rỉ**: Gợi ý theo 1 phim (`tfidf_hybrid_090_008_002`: `NDCG@10 = 0,0175`, `HR@10 = 0,1117` — khác loại bài toán *"phim tương tự"* vs *"phim kế tiếp"*) chỉ đạt xấp xỉ **một phần tư** `most_popular_train_only` (`0,0729`), còn cá nhân hóa `0,90/0,08/0,02` (`profile_090_008_002_leak_free`: `NDCG@10 = 0,0386 [0,0319, 0,0456]`, độ phủ `21,32%`) đạt xấp xỉ **một nửa** (`0,0386` vs `0,0729`).
  - **Đường đánh đổi chính xác–độ phủ (Accuracy–Coverage Tradeoff)**: Trong phép thử không rò rỉ, cấu hình `profile_hybrid_leak_free` (`0,60/0,20/0,20`) đạt `NDCG@10 = 0,0843 [0,0734, 0,0948]` — cao hơn `most_popular_train_only` khoảng `+0,0114` ở `K=10` đồng thời giữ độ phủ cao hơn baseline phổ biến (`3,95%` so với `1,10%` của `most_popular_train_only`), nhưng đánh đổi bằng việc độ phủ rớt mạnh so với bản cá nhân hóa `0,90/0,08/0,02` (từ `21,32%` xuống `3,95%`). Hơn nữa, cấu hình này dùng độ phổ biến từ tập train MovieLens — **tín hiệu mà sản phẩm thật chưa có** — nên không thể đưa nguyên trạng vào production. Thử nghiệm ablation với tín hiệu TMDb có sẵn (`log1p(vote_count)` + Bayesian `vote_average`, trọng số `0,50/0,25/0,25`, nguồn chuẩn `phase10_eval.json`) đạt `NDCG@10 = 0,0709 [0,0613, 0,0816]`, `HR@10 = 0,3533 [0,3183, 0,3900]` (tương đương `most_popular_train_only`, chênh `-0,0019 [-0,0138, 0,0091]`, vẫn còn nguy cơ rò rỉ do `vote_count` tích lũy đến hiện tại).
  - **Mốc tham chiếu Lọc Cộng tác (Item-kNN, chỉ để so sánh học thuật, dẫn từ `tests/baselines/phase10_eval.json`)**:
    - Trên cùng phân hoạch train-only (`600` user), `item_knn_user_cf` (`shrink=0, k=all`) đạt `NDCG@10 = 0,0865 [0,0755, 0,0977]`, `HR@10 = 0,3967`, độ phủ `10,57%` — gấp ~3× `tfidf_user_profile_pure_cosine` (`0,0294`, chênh `+0,0571 [0,0448, 0,0694]`), khẳng định nội dung thuần yếu hơn lọc cộng tác rõ rệt.
    - Tuy nhiên, so với bản lai không rò rỉ `profile_hybrid_leak_free` (`0,0843`), chênh lệch của `item_knn_user_cf` chỉ là `+0,0022 [-0,0090, 0,0134]` (CI chứa `0`, **không khác biệt có ý nghĩa thống kê** trên phân hoạch này, dù Item-kNN giữ độ phủ cao hơn: `10,57%` vs `3,95%`).
    - Thí nghiệm *"co-liked"* cho bài toán 1 phim trùng đúng với thí nghiệm `last_item` (`tfidf_pure_last_item = 0,0141`, `tfidf_hybrid_090_008_002 = 0,0175`, `item_knn_last_item = 0,0434`), không phải bằng chứng độc lập mới. Thống kê mô tả cho thấy gợi ý nội dung có `genre_overlap@10 = 88,22%` và `director_match@10 = 8,63%` (so với `71,02%` / `2,07%` của `item_knn_last_item`) — chỉ dùng để mô tả độ đồng nhất nội dung, không làm bằng chứng chất lượng vì hai bài toán (*"phim tương tự"* vs *"phim kế tiếp"*) đo hai việc khác nhau.
  - **Tách trọng số triển khai theo bài toán & Hướng phát triển**:
    - `/api/recommend/<id>` (*"phim tương tự"*): giữ nguyên **`0,90 / 0,08 / 0,02`** (khớp baseline v1.0, tối ưu độ tương đồng nội dung).
    - `/api/recommend/personal` (*"dành cho bạn"*): sử dụng **`0,50 / 0,25 / 0,25`** với điểm Bayesian TMDb (`m=50`) + `log1p(vote_count)` (chọn trên validation; có nguy cơ rò rỉ thời gian do `vote_count` tích lũy). Trên test, cấu hình này đạt `NDCG@10 = 0,0709 [0,0613, 0,0816]`, **tương đương** `most_popular_train_only` (`0,0729`, chênh `-0,0019 [-0,0138, 0,0091]`, KHÔNG vượt), chỉ khác ở độ phủ cao hơn (`5,28%` vs `1,10%`) và đa dạng trong danh sách thấp hơn (`0,9332` vs `0,9688`).
    - **Hướng phát triển**: Khi hệ thống tích lũy đủ tương tác thật từ bảng `feedback`/`watchlist` của người dùng sản phẩm, sẽ bổ sung `Item-kNN` huấn luyện từ chính dữ liệu đó. Dữ liệu MovieLens chỉ dùng để đánh giá ngoại tuyến, không đóng gói vào sản phẩm.
- **Mù tông màu ở gợi ý thuần nội dung**: Ở chế độ gợi ý theo một phim đơn lẻ (`/api/recommend/<id>`), trùng lặp từ khóa bề mặt vẫn có thể kéo theo phim khác tông màu (ví dụ *Interstellar* hoặc *Inception* có thể kéo theo phim hoạt hình cùng chủ đề vũ trụ/giấc mơ).
- **Bão hòa chuẩn hóa `popularity/100`**: Có **136** phim (**0,86%** danh mục) có `popularity >= 100,0` bị cắt trần tại `1,0`.

---

## 3. Chất lượng Dữ liệu & Trùng lặp Tựa đề

- **Định nghĩa đếm trùng tựa đề** (tính tự động trong `docs/build_facts.py` trên **15.871 tác phẩm (15.421 phim điện ảnh, 450 phim bộ TV)**):
  - **Khớp chính xác phân biệt chữ hoa/thường sau khi cắt khoảng trắng** (`title.str.strip()`): **520** tựa đề bị trùng, ảnh hưởng **1.105** bản ghi (**6,96%**).
  - **Không phân biệt chữ hoa/thường** (`title.str.strip().str.lower()`): **524** tựa đề bị trùng, ảnh hưởng **1.115** bản ghi (**7,03%**).
  - Hệ thống xử lý an toàn bằng cách tra cứu và gợi ý qua khóa chính duy nhất `movieId` (`Int64`).
- **Tỷ lệ phim điện ảnh vs phim bộ TV và rủi ro khóa đơn `id`**: Danh mục gồm **15.871 tác phẩm (15.421 phim điện ảnh, 450 phim bộ TV)** — trong đó `450` là cận dưới do crawler thu thập phim điện ảnh trước và khử trùng bằng `seen_ids` theo `id` đơn. Vì TMDb dùng 2 không gian số độc lập cho `movie_id` và `tv_id`, khóa `MERGE`/dedup hiện tại dùng `id` đơn tiềm ẩn nguy cơ trùng số; tầng nạp đã bổ sung guard chặn ghi đè khác `media_type` (`delta_bronze.py`, `on_demand_ingest.py`), hướng khắc phục triệt để ở phiên bản sau là chuyển sang khóa ghép `(media_type, id)`. Tầng Gold và `recommender_index.joblib` hiện không lưu cột `media_type`, nên giao diện Web chưa phân biệt nhãn phim điện ảnh với phim bộ TV.
- **Thiếu từ khóa (`keywords_clean`)**: **1.128** phim (**7,11%**) có `keywords_clean` rỗng do nguồn TMDb chưa gắn thẻ từ khóa; các phim này vẫn có `metadata_soup` hợp lệ nhờ `overview`, `genres` và `credits` (tỷ lệ rỗng `metadata_soup = 0,0%`).
- **Bảng di sản `links.csv` & `ratings.csv`**: Là dữ liệu giả lập tương thích lược đồ MovieLens (`userId=1`), không được sử dụng trong tầng Silver, Gold hay mô hình ML.

---

## 4. Vận hành & Hạ tầng

- **Phim mới từ Fast-Path (`NOT_IN_MODEL_YET`)**: Khi bật Fast-Path ghi dữ liệu trong ảnh Docker phục vụ (`requirements-serving.txt` không cài `deltalake`/`duckdb`), phim mới cào tức thời chỉ ghi nối tiếp vào Bronze CSV (còn khi chạy cục bộ có `deltalake` mới đồng thời MERGE vào Bronze Delta), trả về cờ `recommendable: false`; phim chỉ tham gia ma trận TF-IDF sau lần chạy `src/pipeline/refresh_pipeline.py` tiếp theo + hot reload (dịch vụ `refresher` trong `docker-compose.prod.yml` chạy với `--engine pandas`).
- **Định hướng mở rộng cụm phân tán**: `docs/future/spark_session.py` chỉ là cấu hình tham khảo cho PySpark/Iceberg khi dữ liệu vượt quy mô máy đơn; luồng v2 sử dụng **DuckDB + Delta Lake (`deltalake`) + Pandas/PyArrow** phù hợp hoàn toàn với tập dữ liệu ~110 MB.
- **Làm mới dữ liệu trên GitHub-hosted runner**: Vì `data/` nằm ngoài git, `.github/workflows/refresh.yml` chỉ là kiểm tra sức khỏe CLI/Registry mẫu; để tự động cập nhật dữ liệu định kỳ thật cần chạy `src/pipeline/refresh_pipeline.py` trên máy chủ tự quản có lưu `data/`, `TMDB_API_KEY` và quyền truy cập nội bộ `/api/admin/reload`.
- **SQLite cho bản demo**: Lưu trữ người dùng hiện dùng SQLite (1 tệp bền qua Docker volume); khi cần triển khai nhiều node API song song, cần chuyển sang PostgreSQL (lược đồ SQL đã thiết kế tương thích).
