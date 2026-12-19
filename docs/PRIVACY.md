# Chính sách Quyền riêng tư & Giấy phép Dữ liệu

## 1. Dữ liệu người dùng (Zero-PII Anonymous Store)

Hệ thống cá nhân hóa gợi ý (`src/serving/user_store.py`) được thiết kế theo nguyên tắc **thu thập tối thiểu (Data Minimization)**:

- **Định danh ẩn danh**: Khi người dùng tương tác lần đầu, server cấp một cookie ngẫu nhiên `ml_uid` (UUIDv4, `HttpOnly`, `SameSite=Lax`, thời hạn 1 năm). Hệ thống **không** thu thập họ tên, email, mật khẩu, số điện thoại hay thông tin nhận dạng cá nhân (PII).
- **4 bảng lưu trữ tối thiểu trong SQLite** (`data/user/users.db`, cấu trúc SQL chuẩn sẵn sàng chuyển sang PostgreSQL):
  1. `users (user_id, created_at)` — mã UUID ẩn danh.
  2. `feedback (user_id, movie_id, action, updated_at)` — danh sách phim thích (`like`) / không thích (`dislike`).
  3. `watchlist (user_id, movie_id, added_at)` — danh sách phim muốn xem.
  4. `impressions (id, user_id, movie_id, source, clicked, created_at)` — ghi nhận gợi ý đã hiển thị để đánh giá chất lượng.
- **Quyền tự xóa dữ liệu**: Người dùng có thể xóa toàn bộ dữ liệu của mình bất kỳ lúc nào qua nút **"Xóa dữ liệu của tôi"** trên giao diện Web UI (`/`) hoặc gọi trực tiếp:
  ```bash
  curl -X DELETE http://localhost:5000/api/user/me
  ```
  Lệnh này xóa bản ghi `users` kèm xóa tầng (`ON DELETE CASCADE`) toàn bộ `feedback`, `watchlist`, `impressions` và hủy cookie `ml_uid`.
- Trang giải thích công khai cho người dùng cuối được phục vụ trực tiếp tại `GET /privacy` (`src/serving/static/privacy.html`).

---

## 2. Nhật ký hệ thống & Bảo mật bí mật

- Log ứng dụng xuất ở định dạng JSON có cấu trúc; bộ lọc `tmdb_client._sanitize_log()` tự động che `TMDB_API_KEY` thành `***` trước khi ghi log.
- Tệp `.env` bị chặn bởi cả `.gitignore` và `.dockerignore`; ảnh Docker không chứa khóa API.

---

## 3. Giấy phép dữ liệu bên thứ ba

- **Mã nguồn dự án**: Giấy phép **MIT** ([LICENSE](../LICENSE)) — chỉ áp dụng cho mã nguồn.
- **TMDb API**: *This product uses the TMDB API but is not endorsed or certified by TMDB.* Siêu dữ liệu phim, bài đánh giá và poster thuộc quyền sở hữu của The Movie Database (TMDb); dữ liệu thô (`data/`) không được đưa vào kho git công khai.
- **MovieLens (`ml-latest-small`)**: Thuộc bản quyền GroupLens Research, chỉ sử dụng cho mục đích **đánh giá ngoại tuyến (nghiên cứu & giáo dục phi thương mại)**. Dữ liệu MovieLens tải qua đường dẫn chính thức vào `data/external/` (bị chặn bởi `.gitignore`), không commit và không phân phối lại.
