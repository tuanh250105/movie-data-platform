# Chính sách Quyền riêng tư & Giấy phép Dữ liệu

## 1. Dữ liệu người dùng (Lưu trữ ẩn danh tối thiểu — Data Minimization)

Hệ thống cá nhân hóa gợi ý (`src/serving/user_store.py`) được thiết kế theo nguyên tắc **thu thập tối thiểu (Data Minimization)**:

- **Định danh ẩn danh**: Khi người dùng tương tác lưu sở thích lần đầu, server cấp một cookie ngẫu nhiên `ml_uid` (UUIDv4, `HttpOnly`, `SameSite=Lax`, tự bật cờ `Secure` khi chạy qua HTTPS / `FORCE_SECURE_COOKIE=true`, thời hạn 1 năm). Hệ thống **không** thu thập họ tên, email, mật khẩu, số điện thoại hay thông tin nhận dạng cá nhân.
- **Thời hạn lưu giữ & Địa chỉ IP**: Phiên không hoạt động sẽ tự động được dọn sạch sau **365 ngày**. Địa chỉ IP của người dùng chỉ được giữ tạm trong bộ nhớ RAM để áp dụng giới hạn tốc độ chống spam (rate limiting), không lưu vào cơ sở dữ liệu người dùng.
- **Tải ảnh áp phích từ TMDb & Nhật ký proxy**: Hình ảnh áp phích phim được trình duyệt tải trực tiếp từ `image.tmdb.org` (với `referrerpolicy="no-referrer"`), do đó địa chỉ IP trình duyệt sẽ kết nối tới máy chủ/CDN của TMDb khi hiển thị ảnh. Máy chủ proxy (như Caddy) có thể ghi nhận nhật ký truy cập HTTP cơ bản phục vụ vận hành và bảo mật.
- **Bảo vệ CSRF cho các endpoint thay đổi trạng thái** (`POST /api/feedback`, `POST /api/watchlist`, `POST /api/impressions`, `DELETE /api/user/me`):
  - Nếu request mang header `Origin` hoặc `Referer` từ tên miền khác `request.host`, server từ chối bằng `HTTP 403 (CSRF_ORIGIN_MISMATCH)`.
  - Khi **vắng cả `Origin` lẫn `Referer`** (ví dụ gọi từ `curl` hoặc client CLI không phải trình duyệt), server **cho qua** để giữ tính tiện dụng API; trên trình duyệt thật, `SameSite=Lax` + việc trình duyệt luôn gửi `Origin` với cross-site `POST`/`DELETE` + yêu cầu `Content-Type: application/json` ngăn chặn tấn công CSRF.
- **4 bảng lưu trữ tối thiểu trong SQLite** (`data/user/users.db`, cấu trúc SQL chuẩn sẵn sàng chuyển sang PostgreSQL):
  1. `users (user_id, created_at)` — mã UUID ẩn danh.
  2. `feedback (user_id, movie_id, action, updated_at)` — danh sách phim thích (`like`) / không thích (`dislike`).
  3. `watchlist (user_id, movie_id, added_at)` — danh sách phim muốn xem.
  4. `impressions (id, user_id, movie_id, source, clicked, created_at)` — ghi nhận gợi ý đã hiển thị để đánh giá chất lượng.
- **Quyền tự xóa dữ liệu**: Người dùng có thể xóa toàn bộ dữ liệu của mình bất kỳ lúc nào qua nút **"Xóa dữ liệu của tôi"** trên giao diện Web UI (`/`) hoặc gọi trực tiếp:
  ```bash
  curl -X DELETE -b cookies.txt http://localhost:5000/api/user/me
  ```
  Lệnh này xóa bản ghi `users` kèm xóa tầng (`ON DELETE CASCADE`) toàn bộ `feedback`, `watchlist`, `impressions` và hủy cookie `ml_uid`.
- Trang giải thích công khai cho người dùng cuối được phục vụ trực tiếp tại `GET /privacy` (`src/serving/static/privacy.html`).

---

## 2. Nhật ký hệ thống & Bảo mật bí mật

- Log ứng dụng xuất ở định dạng JSON có cấu trúc; bộ lọc `tmdb_client.sanitize_log_message()` tự động che `TMDB_API_KEY` thành `***` trước khi ghi log.
- Tệp `.env` bị chặn bởi cả `.gitignore` và `.dockerignore`; ảnh Docker không chứa khóa API.

---

## 3. Giấy phép dữ liệu bên thứ ba

- **Mã nguồn dự án**: Giấy phép **MIT** ([LICENSE](../LICENSE)) — chỉ áp dụng cho mã nguồn.
- **TMDb API**: *This product uses the TMDB API but is not endorsed or certified by TMDB.* Siêu dữ liệu phim, bài đánh giá và poster thuộc quyền sở hữu của The Movie Database (TMDb); dữ liệu thô (`data/`) không được đưa vào kho git công khai.
- **MovieLens (`ml-latest-small`)**: Thuộc bản quyền GroupLens Research, chỉ sử dụng cho mục đích **đánh giá ngoại tuyến (nghiên cứu & giáo dục phi thương mại)**. Dữ liệu MovieLens tải qua đường dẫn chính thức vào `data/external/` (bị chặn bởi `.gitignore`), không commit và không phân phối lại.
