# Giao thức Đánh giá Ngoại tuyến Pha 10 (Đăng ký trước khi chạy thực nghiệm)

Tài liệu này được ghi và commit **trước** khi chạy các thực nghiệm Pha 10 nhằm đảm bảo tính khách quan (không điều chỉnh giao thức hay ngưỡng sau khi thấy kết quả test).

---

## 1. Dữ liệu & Phân hoạch chung (kế thừa Pha 2)

- **Bộ dữ liệu**: MovieLens `ml-latest-small` (GroupLens Research, chỉ dùng đánh giá phi thương mại, không commit).
  - Kiểm tra thực tế thư mục `data/external/ml-latest-small/`: chỉ có `links.csv`, `movies.csv`, `ratings.csv`, `tags.csv`, `README.txt` — **không có Tag Genome**. Do đó loại bỏ hoàn toàn phần đánh giá bằng tag genome.
- **Độ phủ khớp nối**: `4.985 / 9.724` phim (`51,26%`), `82.166 / 100.836` lượt đánh giá (`81,48%`) sau khi loại 20 ID phim bộ TV (`media_type='tv'`) bị trùng số với `tmdbId` phim điện ảnh, **`600` người dùng** có `>= 5` tương tác dương (`rating >= 4,0`).
- **Phân hoạch theo thời gian cố định** (`seed = 42`): mỗi người dùng chia `60%` train / `20%` validation / `20%` test theo `timestamp` tăng dần (`tests/baselines/recsys_split_meta.json`).

---

## 2. Giao thức A — Mốc tham chiếu Lọc Cộng tác Item-kNN (Đề xuất ii)

- **Mục đích**: Cung cấp mốc tham chiếu Collaborative Filtering (chỉ dùng để so sánh học thuật trong khóa luận, **không** đưa vào production vì sản phẩm chưa đủ dữ liệu tương tác người dùng thật).
- **Dữ liệu huấn luyện**: Ma trận tương tác nhị phân user–item `R` xây dựng **100% từ tập `train_by_user` ONLY** (tuyệt đối không dùng validation/test).
- **Độ tương đồng Item-kNN có hệ số co (Shrinkage Cosine)**:
  $$\text{sim}_{\text{shrunk}}(i, j) = \frac{c_{ij}}{c_{ij} + \lambda} \cdot \frac{c_{ij}}{\sqrt{n_i \cdot n_j}}$$
  với $c_{ij}$ là số user cùng thích cả $i$ và $j$ trong train, $n_i$ là số user thích $i$ trong train, và $\lambda$ là hệ số shrink.
- **Tinh chỉnh siêu tham số**: Chỉ tune lưới `shrink` $\lambda \in \{0, 5, 10, 20, 50, 100\}$ và `k_neighbors` $\in \{20, 50, 100, \text{all}\}$ **trên tập validation** tối ưu `NDCG@10`.
- **Đánh giá trên tập test (chạy đúng 1 lần sau khi chọn siêu tham số)**:
  - Chỉ số chính: **`NDCG@10`** và **`HR@10`** (kèm đầy đủ `P/R/NDCG/HR/Cov/Div` tại `K = 5, 10, 20` và bootstrap 95% CI 1.000 lần).
  - Kiểm định **paired bootstrap (1.000 lần)** trên chênh lệch theo từng người dùng so với:
    1. `most_popular_train_only`
    2. `profile_hybrid_leak_free`
    3. `tfidf_user_profile_pure_cosine`
- **Cam kết trung thực**: Báo cáo nguyên trạng kết quả, kể cả khi Item-kNN thắng rõ ràng các mô hình Content-Based.

---

## 3. Giao thức B — Đánh giá thu hẹp chức năng *"Phim tương tự"* (Đề xuất i)

- **Mục đích**: Đánh giá trực tiếp bài toán item-to-item (`/api/recommend/<id>`) bằng thước đo **Co-Liked** không mang tính vòng tròn.
- **Thước đo chính duy nhất (`Co-Liked@K`, `K = 5, 10, 20`)**:
  - Với mỗi người dùng $u \in \{1..600\}$, lấy phim nguồn là **phim thích gần nhất trong tập train** ($m_{\text{seed}} = \text{train\_seq}[u][-1]$), sinh Top-$K$ phim tương tự (loại trừ các phim đã thấy trong train + val), đo `HitRate@K` và `NDCG@K` so với tập phim người dùng thích trong tập test (`test_by_user[u]`).
  - So sánh cùng điều kiện giữa 5 phương pháp:
    1. `tfidf_hybrid_090_008_002` (công thức production hiện tại)
    2. `tfidf_pure_last_item` (TF-IDF cosine thuần)
    3. `item_knn_last_item` (Top-$K$ láng giềng Item-kNN của $m_{\text{seed}}$, train-only)
    4. `most_popular_train_only` (baseline phổ biến không rò rỉ)
    5. `random`
  - **Genre/Director overlap**: Chỉ tính như **thống kê mô tả** độ nhất quán siêu dữ liệu của Top-10 (không dùng làm bằng chứng chất lượng vì `metadata_soup` đã gán trọng số cho thể loại/đạo diễn).

---

## 4. Giao thức C — Ablation Thước Phổ biến Triển khai được từ TMDb (Mục 4 Pha 10)

- **Mục đích**: Kiểm tra thành phần chất lượng dùng tín hiệu **có sẵn trong sản phẩm** (`log1p(vote_count)` chuẩn hóa + điểm trung bình Bayesian của `vote_average` theo `vote_count` với prior `m = 50`), trên cùng lưới trọng số 9 điểm **chỉ chọn trên validation**, đánh giá 1 lần trên test với paired bootstrap so với `most_popular_train_only`.
- **Ràng buộc**: Chỉ là ablation nghiên cứu (**không đổi trọng số production `0,90/0,08/0,02`**); ghi rõ nguy cơ rò rỉ thời gian còn lại do `vote_count` của TMDb tích lũy đến thời điểm hiện tại.
