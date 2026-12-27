# Đánh giá Ngoại tuyến Hệ thống Gợi ý bằng MovieLens (Pha 2)

## 1. Điều khoản sử dụng dữ liệu MovieLens
- **Nguồn chính thức**: GroupLens Research (`ml-latest-small`, tải từ `https://files.grouplens.org/datasets/movielens/ml-latest-small.zip`).
- **Phạm vi giấy phép**: Chỉ sử dụng cho mục đích **nghiên cứu và giáo dục phi thương mại**; **không** phân phối lại dữ liệu gốc, **không** commit vào repository (`data/external/` đã được chặn trong `.gitignore`).

## 2. Độ phủ khớp nối (`tmdbId`) & Thiên kiến phần giao
- Phim khớp được: **4,985 / 9,724** (51.26%).
- Lượt đánh giá khớp được: **82,166 / 100,836** (81.48%).
- Số người dùng đánh giá (>= 5 tương tác dương `rating >= 4.0`, chia theo thời gian 60/20/20): **600** người dùng.
- *Thiên kiến phần giao (Intersection Bias)*: Tập đánh giá chỉ xét các phim xuất hiện đồng thời trong MovieLens và kho 15.871 phim TMDb (nghiêng về phim phổ biến/được chấm điểm nhiều hơn).

## 3. Kết quả trên tập Test theo thời gian (K = 10, Bootstrap 95% CI 200 lần)

| Mô hình | Precision@10 | Recall@10 | NDCG@10 (95% CI) | HitRate@10 | Coverage@10 | Diversity@10 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `random` | 0.0042 | 0.0017 | **0.0046** `[0.0028, 0.0067]` | 0.0417 | 0.6985 | 0.9862 |
| `most_popular` | 0.0372 | 0.0341 | **0.0392** `[0.0320, 0.0475]` | 0.2400 | 0.0076 | 0.9560 |
| `most_popular_train_only` | 0.0535 | 0.0589 | **0.0729** `[0.0628, 0.0838]` | 0.3317 | 0.0110 | 0.9688 |
| `tfidf_pure_last_item` | 0.0110 | 0.0106 | **0.0141** `[0.0103, 0.0184]` | 0.0950 | 0.4959 | 0.8988 |
| `tfidf_hybrid_090_008_002` | 0.0138 | 0.0123 | **0.0175** `[0.0131, 0.0227]` | 0.1117 | 0.4816 | 0.8999 |
| `tfidf_user_profile_pure_cosine` | 0.0230 | 0.0183 | **0.0294** `[0.0236, 0.0361]` | 0.1767 | 0.2281 | 0.8949 |
| `tfidf_user_profile_090_008_002` | 0.0303 | 0.0254 | **0.0376** `[0.0311, 0.0452]` | 0.2200 | 0.2104 | 0.8976 |
| `tfidf_user_profile_hybrid` | 0.0412 | 0.0363 | **0.0530** `[0.0456, 0.0615]` | 0.2783 | 0.1474 | 0.9135 |
| `profile_090_008_002_leak_free` | 0.0308 | 0.0263 | **0.0386** `[0.0319, 0.0456]` | 0.2317 | 0.2132 | 0.8976 |
| `profile_hybrid_leak_free` | 0.0622 | 0.0668 | **0.0843** `[0.0734, 0.0948]` | 0.3800 | 0.0395 | 0.9536 |

- **Trọng số tối ưu chọn trên tập Validation** cho `tfidf_user_profile_hybrid`: `sim=0.8, rating=0.12, pop=0.08` (val NDCG@10 = `0.0653`).
- Chi tiết đầy đủ tại `K = 5, 10, 20` lưu trong `tests/baselines/recsys_eval.json`.
