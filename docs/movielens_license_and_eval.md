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
| `random` | 0.0027 | 0.0016 | **0.0023** `[0.0013, 0.0036]` | 0.0250 | 0.6961 | 0.9861 |
| `most_popular` | 0.0372 | 0.0341 | **0.0392** `[0.0320, 0.0475]` | 0.2400 | 0.0076 | 0.9560 |
| `most_popular_train_only` | 0.0532 | 0.0587 | **0.0727** `[0.0627, 0.0835]` | 0.3300 | 0.0110 | 0.9688 |
| `tfidf_pure_last_item` | 0.0112 | 0.0106 | **0.0141** `[0.0104, 0.0185]` | 0.0950 | 0.4915 | 0.8983 |
| `tfidf_hybrid_090_008_002` | 0.0137 | 0.0122 | **0.0173** `[0.0129, 0.0222]` | 0.1117 | 0.4777 | 0.8997 |
| `tfidf_user_profile_pure_cosine` | 0.0230 | 0.0182 | **0.0292** `[0.0236, 0.0357]` | 0.1767 | 0.2282 | 0.8949 |
| `tfidf_user_profile_090_008_002` | 0.0295 | 0.0251 | **0.0366** `[0.0303, 0.0438]` | 0.2183 | 0.2082 | 0.8979 |
| `tfidf_user_profile_hybrid` | 0.0347 | 0.0301 | **0.0416** `[0.0353, 0.0487]` | 0.2417 | 0.1239 | 0.9236 |
| `profile_090_008_002_leak_free` | 0.0308 | 0.0262 | **0.0385** `[0.0318, 0.0454]` | 0.2317 | 0.2126 | 0.8975 |
| `profile_hybrid_leak_free` | 0.0618 | 0.0666 | **0.0841** `[0.0730, 0.0947]` | 0.3767 | 0.0394 | 0.9537 |

- **Trọng số tối ưu chọn trên tập Validation** cho `tfidf_user_profile_hybrid`: `sim=0.8, rating=0.12, pop=0.08` (val NDCG@10 = `0.0548`).
- Chi tiết đầy đủ tại `K = 5, 10, 20` lưu trong `tests/baselines/recsys_eval.json`.
