# Hướng dẫn kết nối Power BI Desktop vào tầng Silver Parquet

Tài liệu này hướng dẫn kết nối trực tiếp **Power BI Desktop** vào các tệp Apache Parquet nén Snappy tại tầng **Silver** (`data/silver/`) mà không cần dựng thêm máy chủ cơ sở dữ liệu hay BI server trung gian.

---

## 1. Dữ liệu đầu vào (tầng Silver — `data/silver/`)

Sau khi chạy `python run_pipeline.py --engine duckdb` (hoặc `--engine pandas`), thư mục `data/silver/` chứa 4 bảng chuẩn hóa (tổng **62.231 bản ghi**, **45,12 MB** Parquet Snappy):

| Tệp Parquet | Số dòng | Số cột | Khóa chính / Khóa ngoại | Mục đích phân tích BI |
| :--- | :---: | :---: | :--- | :--- |
| `silver_movies.parquet` | 15.871 | 24 | `id` (PK, `Int64`) | Bảng Dimension/Fact phim: doanh thu, ngân sách, điểm đánh giá, năm phát hành, thể loại phẳng `genres_clean`. |
| `silver_credits.parquet` | 15.871 | 7 | `id` (FK → `silver_movies.id`) | Đạo diễn (`director_clean`), diễn viên chính (`top_cast_clean`), biên kịch/nhà sản xuất. |
| `silver_keywords.parquet` | 15.871 | 3 | `id` (FK → `silver_movies.id`) | Từ khóa chủ đề (`keywords_clean`). |
| `silver_reviews.parquet` | 14.618 | 8 | `review_id` (PK), `movie_id` (FK) | Phân tích cảm xúc khán giả (`sentiment_label`: `positive` 10.300, `negative` 3.244, `unlabeled` 1.074). |

*(Lưu ý: Khi chạy với `--engine duckdb`, thư mục `data/silver/delta/` còn chứa bảng Delta Lake hỗ trợ lịch sử phiên bản; Power BI Desktop đọc trực tiếp tệp `.parquet` ở `data/silver/` nhanh và không cần connector ngoài.)*

---

## 2. Các bước kết nối trong Power BI Desktop

1. Mở **Power BI Desktop** → chọn **Get Data → More… → Parquet** (hoặc **File → Folder** trỏ tới `C:\Project\data-platform\data\silver\` và lọc đuôi `.parquet`).
2. Nạp lần lượt 4 tệp: `silver_movies.parquet`, `silver_credits.parquet`, `silver_keywords.parquet`, `silver_reviews.parquet`.
3. Vào tab **Model view** để thiết lập quan hệ:
   - `silver_movies[id]` `1 : 1` `silver_credits[id]`
   - `silver_movies[id]` `1 : 1` `silver_keywords[id]`
   - `silver_movies[id]` `1 : *` `silver_reviews[movie_id]`
4. Lọc mẫu thiếu điểm khi tính tỷ lệ tích cực/tiêu cực:
   - Dùng bộ lọc `silver_reviews[sentiment_label] <> "unlabeled"` (tập có điểm: **13.544** bài, tỷ lệ **76,05%** dương / **23,95%** âm).

---

## 3. Làm mới dữ liệu (Refresh)

- Mỗi khi chạy lại pipeline (`python run_pipeline.py --engine duckdb` hoặc `python src/pipeline/refresh_pipeline.py`), các tệp `.parquet` trong `data/silver/` được ghi nguyên tử (atomic write).
- Trong Power BI Desktop, bấm **Refresh** để cập nhật toàn bộ báo cáo.
- Với triển khai tự động trên Power BI Service, cần cấu hình **On-Premises Data Gateway** trỏ tới máy chủ chứa thư mục `data/silver/` (hướng mở rộng khi triển khai doanh nghiệp).
