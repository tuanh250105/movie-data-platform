# Đánh giá Ngoại tuyến Hệ thống Gợi ý bằng MovieLens (Pha 2)

## 1. Điều khoản sử dụng dữ liệu MovieLens
- **Nguồn chính thức**: GroupLens Research (`ml-latest-small`, tải từ `https://files.grouplens.org/datasets/movielens/ml-latest-small.zip`).
- **Phạm vi giấy phép**: Chỉ sử dụng cho mục đích **nghiên cứu và giáo dục phi thương mại**; **không** phân phối lại dữ liệu gốc, **không** commit vào repository (`data/external/` đã được chặn trong `.gitignore`).

## 2. Độ phủ khớp nối (`tmdbId`) & Thiên kiến phần giao
- Phim khớp được: **5,005 / 9,724** (51.47%).
- Lượt đánh giá khớp được: **82,247 / 100,836** (81.57%).
- Số người dùng đánh giá (>= 5 tương tác dương `rating >= 4.0`, chia theo thời gian 60/20/20): **600** người dùng.
- *Thiên kiến phần giao (Intersection Bias)*: Tập đánh giá chỉ xét các phim xuất hiện đồng thời trong MovieLens và kho 15.871 phim TMDb (nghiêng về phim phổ biến/được chấm điểm nhiều hơn).

## 3. Kết quả trên tập Test theo thời gian (K = 10, Bootstrap 95% CI 200 lần)

| Mô hình | Precision@10 | Recall@10 | NDCG@10 (95% CI) | HitRate@10 | Coverage@10 | Diversity@10 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `random` | 0.0027 | 0.0016 | **0.0030** `[0.0015, 0.0045]` | 0.0267 | 0.7013 | 0.9861 |
| `most_popular` | 0.0372 | 0.0341 | **0.0392** `[0.0327, 0.0458]` | 0.2400 | 0.0076 | 0.9560 |
| `tfidf_pure_last_item` | 0.0112 | 0.0106 | **0.0141** `[0.0100, 0.0186]` | 0.0950 | 0.4915 | 0.8983 |
| `tfidf_hybrid_090_008_002` | 0.0137 | 0.0122 | **0.0173** `[0.0132, 0.0217]` | 0.1117 | 0.4777 | 0.8997 |
| `tfidf_user_profile_hybrid` | 0.0347 | 0.0301 | **0.0416** `[0.0347, 0.0483]` | 0.2417 | 0.1239 | 0.9236 |

- **Trọng số tối ưu chọn trên tập Validation** cho `tfidf_user_profile_hybrid`: `sim=0.8, rating=0.12, pop=0.08` (val NDCG@10 = `0.0548`).
- Chi tiết đầy đủ tại `K = 5, 10, 20` lưu trong `tests/baselines/recsys_eval.json`.
