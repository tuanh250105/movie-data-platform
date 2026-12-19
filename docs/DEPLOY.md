# Hướng dẫn Triển khai & Vận hành Sản phẩm (v2)

Tài liệu này mô tả cách triển khai **Movie and TV Show Data Lakehouse Platform** bằng Docker cho cả môi trường phát triển và môi trường công khai (production), kèm quy trình sao lưu/khôi phục và định mức tài nguyên đo thực tế.

---

## 1. Cấu hình biến môi trường

Sao chép `.env.example` sang `.env` (không bao giờ commit `.env` vào git):

| Biến môi trường | Mặc định | Ý nghĩa |
| :--- | :--- | :--- |
| `TMDB_API_KEY` | *(trống)* | Khóa TMDb API. Không có khóa → API vẫn chạy bình thường, Fast-Path tự tắt (`DISABLED`). |
| `FAST_PATH_ALLOW_WRITE` | `false` | Bản công khai **mặc định tắt ghi** vào `data/raw/`. Chỉ đặt `true` khi chạy nội bộ có mount `./data/raw`. |
| `USER_DB_PATH` | `/app/data/user/users.db` | Đường dẫn SQLite lưu sở thích ẩn danh (like/dislike, watchlist, impressions). |
| `ADMIN_RELOAD_TOKEN` | *(trống)* | Bearer token bảo vệ endpoint `POST /api/admin/reload` để nạp nóng mô hình không dừng dịch vụ. |
| `CORS_ORIGINS` | *(trống)* | Danh sách origin cho phép CORS (để trống khi Web UI phục vụ cùng nguồn gốc tại `/`). |
| `CADDY_DOMAIN` | `:80` | Tên miền công khai cho Caddy tự cấp chứng chỉ HTTPS Let's Encrypt (vd. `movies.example.com`). |

---

## 2. Triển khai môi trường phát triển vs Production (HTTPS)

### A. Chạy cục bộ (không cần `.env`)
```bash
docker compose up -d --build
# Mở http://localhost:5000/ (Web UI) và http://localhost:5000/api/health
```

### B. Triển khai Production kèm Caddy HTTPS (`docker-compose.prod.yml`)
```bash
CADDY_DOMAIN=movies.example.com \
ADMIN_RELOAD_TOKEN=<strong-random-token> \
FAST_PATH_ALLOW_WRITE=false \
docker compose -f docker-compose.prod.yml up -d --build
```
Đặc điểm bảo mật & vận hành của `docker-compose.prod.yml`:
- Chạy bằng user không phải root (`appuser`, `uid=1000`) với `no-new-privileges:true`.
- Hai volume bền: `prod_user_data` (`/app/data/user`) và `prod_models` (`/app/models`).
- Caddy (`caddy:2-alpine`) tự động nén gzip/zstd, gắn header bảo mật (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`), chặn `/api/admin/*` từ bên ngoài (`403 Forbidden`) và tự cấp TLS Let's Encrypt.
- `FAST_PATH_ALLOW_WRITE=false` đảm bảo người dùng công khai không thể kích hoạt ghi đĩa trực tiếp vào kho Bronze.
- **Lưu ý kiểm tra Rate Limit theo IP trên VPS Linux thật**: Trên Docker Desktop (Windows/macOS), lớp mạng cầu nối khiến Caddy chỉ thấy IP cổng Docker (`172.18.0.1`) thay vì IP thật của từng máy khách. Do đó khi triển khai lên VPS Linux thật (đã đặt `TRUSTED_PROXY_COUNT=1`), cần kiểm tra lại phân tách bucket theo IP từ hai địa chỉ nguồn khác nhau:
  ```bash
  # Chạy từ máy khách A (xác nhận X-Forwarded-For giả mạo không đổi được bucket)
  curl -sk -H "X-Forwarded-For: 203.0.113.99" "https://<DOMAIN>/api/search?q=nonexistent_probe"
  # Kiểm tra log container / api/health thấy rate-limit đếm theo IP nguồn thật của máy khách A, tách biệt với máy khách B
  ```

---

## 3. Tài nguyên đo thực tế (`docker stats`) & Cấu hình tối thiểu

Đo thực tế trên ảnh `movie-serving-api:v2` (`python:3.14-slim`, dung lượng **923 MB**, Gunicorn `1 worker × 4 threads`, `uid=1000`, `env_in_image=false`, lưu trong `tests/baselines/v2_phase6_docker_stats.json`):

| Trạng thái | RAM (`docker stats`) | CPU |
| :--- | :---: | :---: |
| **Chờ (Idle)** | **223,7 MiB** | `0,06%` |
| **Tải liên tục (`benchmark_api.py`, 100 lượt)** | **252,5 MiB** | `106,70%` (burst 1 lõi) |

**Cấu hình tối thiểu đề xuất**:
- **RAM**: **512 MiB** (đã đặt giới hạn `memory: 512M` trong `docker-compose.prod.yml`, đủ biên an toàn trên mức đỉnh ~253 MiB).
- **CPU**: **1 vCPU**.
- **Đĩa**: **2 GB** (ảnh Docker ~923 MB + mô hình + SQLite + bản sao lưu).

### Lưu ý quan trọng về độ trễ (Container vs Người dùng cuối)
- **Độ trễ bên trong container** (`127.0.0.1:5000`, 100 lần sau 5 warmup trên `movie-serving-api:v2`): tính toán Recommender **0,74 ms** (p95 **1,21 ms**), toàn HTTP `/api/recommend` **3,96 ms** (p95 **6,55 ms**), `/api/search` **5,46 ms** (p95 **9,08 ms**), `/api/sentiment` **2,79 ms** (p95 **4,30 ms**).
- **Độ trễ người dùng cuối thấy thực tế** sẽ cao hơn số trong container vì cộng thêm RTT mạng internet, bắt tay TLS tại Caddy và thời gian tải ảnh poster từ CDN TMDb. Khi đo từ máy chủ Windows qua cầu nối Docker Desktop (WSL2), p95 HTTP tăng lên ~27–35 ms do chi phí chuyển cổng WSL2.

---

## 4. Sao lưu & Khôi phục (`tools/backup_restore.py`)

Công cụ `tools/backup_restore.py` sử dụng SQLite Online Backup API (an toàn ngay cả khi DB đang mở) kết hợp đóng gói `models/` và kiểm tra mã băm SHA-256 cho từng tệp:

```bash
# Tạo bản sao lưu .tar.gz có timestamp
python tools/backup_restore.py --backup --out-dir backups/ --db data/user/users.db --models models/

# Khôi phục vào thư mục đích và tự động xác minh SHA-256
python tools/backup_restore.py --restore backups/lakehouse_backup_<TIMESTAMP>.tar.gz --target-dir /tmp/restored
```

---

## 5. Làm mới dữ liệu (CLI cục bộ/server tự quản — chưa chạy tự động trên GitHub-hosted runner)

> **Lưu ý kiến trúc**: Vì thư mục `data/` không nằm trong git, workflow `.github/workflows/refresh.yml` trên GitHub-hosted runner chỉ kiểm tra sức khỏe CLI (`model_registry.py --list`, `refresh_pipeline.py --help`) và **chưa tự động cào hay đẩy mô hình lên máy chủ**. Để chạy làm mới định kỳ thật, cần thiết lập cron/systemd (hoặc self-hosted runner) trực tiếp trên máy chủ lưu trữ `data/` có `TMDB_API_KEY` và quyền gọi nội bộ `http://127.0.0.1:5000/api/admin/reload` (Caddy chặn `/api/admin/*` từ bên ngoài).

- **Chạy làm mới trong sandbox hoặc máy chủ nội bộ** (Silver DuckDB → Gold → huấn luyện staged → kiểm tra 4 rào chắn SLA → kích hoạt nguyên tử → đăng ký phiên bản → hot-reload nội bộ):
  ```bash
  python src/pipeline/refresh_pipeline.py --engine duckdb --reload-url http://127.0.0.1:5000/api/admin/reload
  ```
- **Xem danh sách & Rollback phiên bản mô hình**:
  ```bash
  python src/models/model_registry.py --list
  python src/models/model_registry.py --rollback <version_id>
  ```
- **Quy tắc vận hành**: Không chạy pipeline batch ghi đè trực tiếp trong khi Fast-Path đang bật ghi; luôn theo dõi `/api/health` (`model_version`, `data_timestamp`, `refresh_status`).
