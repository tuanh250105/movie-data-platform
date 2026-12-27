# Hướng dẫn Triển khai & Vận hành Sản phẩm (v2)

Tài liệu này mô tả cách triển khai **Movie and TV Show Data Lakehouse Platform** bằng Docker cho cả môi trường phát triển và môi trường công khai (production), kèm quy trình sao lưu/khôi phục và định mức tài nguyên đo thực tế.

---

## 1. Cấu hình biến môi trường

Sao chép `.env.example` sang `.env` (không bao giờ commit `.env` vào git):

| Biến môi trường | Mặc định | Ý nghĩa |
| :--- | :--- | :--- |
| `TMDB_API_KEY` | *(trống)* | Khóa TMDb API (chỉ cấp cho `refresher` hoặc bản dev; **không** truyền vào `movie-serving-api` trong `docker-compose.prod.yml` khi `FAST_PATH_ALLOW_WRITE=false`). |
| `FAST_PATH_ALLOW_WRITE` | `false` | Bản công khai **mặc định tắt ghi** vào `data/raw/`. Chỉ đặt `true` khi chạy nội bộ có mount `./data/raw`. |
| `APP_VERSION` | `v2.0` | Nhãn phiên bản ứng dụng hiển thị ở `/api/health` và chân trang Web UI (tách riêng với `model_version`). |
| `USER_DB_PATH` | `/app/data/user/users.db` | Đường dẫn SQLite lưu sở thích giả danh theo cookie (like/dislike, watchlist, impressions). |
| `ADMIN_RELOAD_TOKEN` | *(trống)* | Token bảo vệ endpoint `POST /api/admin/reload` để nạp nóng mô hình không dừng dịch vụ. |
| `TRUSTED_PROXY_COUNT` | `1` (prod) / `0` (dev) | Số lớp reverse proxy tin cậy cho Werkzeug `ProxyFix` (đặt `1` khi đứng sau Caddy). |
| `FORCE_SECURE_COOKIE` | `false` | Ép gắn cờ `Secure` trên cookie `ml_uid` (đặt `true` khi chạy HTTPS công khai). |
| `ENABLE_CSP_HEADER` | `true` | Bật/tắt header `Content-Security-Policy` tại Flask (mặc định bật, đồng nhất với Caddy). |
| `CORS_ORIGINS` | *(trống)* | Danh sách origin cho phép CORS (để trống khi Web UI phục vụ cùng nguồn gốc tại `/`). |
| `CADDY_DOMAIN` | `:80` | Tên miền công khai cho Caddy tự cấp chứng chỉ HTTPS Let's Encrypt (vd. `movies.example.com`). |
| `API_READ_RATE_LIMIT_PER_MIN` | `120` | Giới hạn lượt gọi đọc (`/api/*` GET) mỗi phút trên mỗi IP. |
| `API_WRITE_RATE_LIMIT_PER_MIN` | `30` | Giới hạn lượt gọi ghi (`/api/*` POST/DELETE) mỗi phút trên mỗi IP. |
| `API_NEW_USERS_PER_IP_PER_HOUR` | `60` | Giới hạn số phiên người dùng mới tạo tối đa mỗi giờ trên mỗi IP. |
| `USER_MAX_FEEDBACK` | `200` | Số mục like/dislike tối đa mỗi người dùng. |
| `USER_MAX_WATCHLIST` | `200` | Số mục Xem sau tối đa mỗi người dùng. |
| `USER_MAX_IMPRESSIONS` | `1000` | Số bản ghi impressions tối đa mỗi người dùng. |
| `USER_RETENTION_DAYS` | `365` | Số ngày không hoạt động trước khi phiên người dùng bị xóa tự động (`purge_inactive_users`). |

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
- Hai volume bền chính: `prod_user_data` (`/app/data/user`) và `prod_models` (`/app/models:ro` — gắn chỉ đọc cho `movie-serving-api`, chỉ `refresher` được quyền ghi).
- **Lưu ý quan trọng về volume `prod_models` khi cập nhật ảnh Docker**: Khi `prod_models` đã được tạo và có dữ liệu, Docker sẽ mount volume này **che (shadow)** thư mục `/app/models` đóng gói sẵn trong ảnh mới. Để cập nhật mô hình lên phiên bản mới, hãy chạy service `refresher` (ghi trực tiếp vào `prod_models` + gọi hot reload), **hoặc** nếu muốn dùng mô hình mới đóng gói trong ảnh thì dừng dịch vụ và xóa/gieo lại volume (`docker volume rm data-platform_prod_models`) trước khi `up -d`.
- `movie-serving-api` **không** mount `env_file: .env` và không nhận `TMDB_API_KEY` trong cấu hình mặc định `FAST_PATH_ALLOW_WRITE=false`.
- Caddy (`caddy:2-alpine`) tự động nén gzip/zstd, gắn header bảo mật (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`), chặn `/api/admin/*` từ bên ngoài (`403 Forbidden`) và tự cấp TLS Let's Encrypt.
- `FAST_PATH_ALLOW_WRITE=false` đảm bảo người dùng công khai không thể kích hoạt ghi đĩa trực tiếp vào kho Bronze.
- **Lưu ý kiểm tra Rate Limit theo IP trên VPS Linux thật**: Hệ thống áp dụng giới hạn tốc độ toàn cục theo IP cho mọi route `/api/*` (`API_READ_RATE_LIMIT_PER_MIN=120`, `API_WRITE_RATE_LIMIT_PER_MIN=30`, trả `HTTP 429` JSON). Trên Docker Desktop (Windows/macOS), lớp mạng cầu nối khiến Caddy chỉ thấy IP cổng Docker (`172.18.0.1`) thay vì IP thật của từng máy khách. Do đó khi triển khai lên VPS Linux thật (đã đặt `TRUSTED_PROXY_COUNT=1`), cần kiểm tra lại phân tách bucket theo IP bằng route đọc vượt ngưỡng `120`:
  ```bash
  # Lặp > 120 lần trên route đọc (kỳ vọng chuyển từ 200 sang 429)
  for i in $(seq 1 130); do curl -sk -o /dev/null -w "%{http_code}\n" "https://<DOMAIN>/api/search?q=a"; done | sort | uniq -c
  # Kiểm tra X-Forwarded-For giả mạo không tạo bucket mới
  curl -sk -H "X-Forwarded-For: 203.0.113.99" "https://<DOMAIN>/api/search?q=a"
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

Công cụ `tools/backup_restore.py` sử dụng SQLite Online Backup API (an toàn ngay cả khi DB đang mở) kết hợp đóng gói `models/`, kiểm tra mã băm SHA-256 và dùng khóa tệp `.restore.lock` khi khôi phục:

```bash
# Chạy cục bộ (bind mount)
python tools/backup_restore.py --backup --out-dir backups/ --db data/user/users.db --models models/
python tools/backup_restore.py --restore backups/lakehouse_backup_<TIMESTAMP>.tar.gz --target-dir /tmp/restored

# Sao lưu & khôi phục trực tiếp từ Docker named volumes (docker-compose.prod.yml)
docker run --rm \
  -v data-platform_prod_user_data:/app/data/user:ro \
  -v data-platform_prod_models:/app/models:ro \
  -v "$(pwd)/backups:/app/backups" \
  movie-serving-api:v2 \
  python tools/backup_restore.py --backup --out-dir /app/backups --db /app/data/user/users.db --models /app/models
```

---

## 5. Làm mới dữ liệu, Chống ghi chồng & Lịch chạy thật trên VPS Linux

> **Lưu ý kiến trúc**: Vì thư mục `data/` không nằm trong git, workflow `.github/workflows/refresh.yml` trên GitHub-hosted runner chỉ kiểm tra sức khỏe CLI (`model_registry.py --list`, `refresh_pipeline.py --help`) và **chưa tự động cào hay đẩy mô hình lên máy chủ**. Trong `docker-compose.prod.yml`, service `refresher` (profile `refresh`) dùng chung các volume bền (`prod_bronze_data`, `prod_silver_data`, `prod_gold_data`, `prod_models`) và gọi reload qua mạng Docker nội bộ `http://movie-serving-api:5000/api/admin/reload`:
> ```bash
> docker compose -f docker-compose.prod.yml run --rm refresher --engine pandas --crawl-target 5
> ```

### A. Cơ chế chống ghi chồng (`src/pipeline/pipeline_lock.py`)
- Mọi tác vụ ghi Bronze/Silver/Gold/models (`refresh_pipeline.py`, `run_pipeline.py`, `tmdb_crawler.py`, Fast-Path `on_demand_ingest.py`, và `backup_restore.py --restore`) đều xin khóa tệp OS độc quyền không chặn (non-blocking `fcntl.flock` trên Linux / `msvcrt.locking` trên Windows) tại `<BRONZE_DIR>/.pipeline.lock` (và `<target_dir>/.restore.lock` khi khôi phục).
- Nếu hai lần `refresh_pipeline.py` chạy chồng nhau: tiến trình thứ hai thoát ngay với mã lỗi **`2`** (`[REFRESH LOCK BUSY]`) mà không làm hỏng dữ liệu hay ghi đè `refresh_status.json`.
- Nếu Fast-Path nhận yêu cầu trong lúc đang chạy làm mới: `/api/search` trả `HTTP 200` với `source: "maintenance_locked"` và thông báo bảo trì thay vì ghi dở dang.
- Khóa được hệ điều hành tự nhả khi tiến trình kết thúc hoặc bị dừng đột ngột (`kill -9` / `SIGKILL`, đã kiểm chứng thực tế trên Linux `python:3.14-slim`).
- **Kiểm chứng qua ranh giới container**: Hai container Linux cùng mount chung **Docker named volume** hoặc **bind mount Windows (WSL2)** đều thấy khóa `fcntl.flock` của nhau (`CROSS_CONTAINER_LOCK_SEEN=True`). Tuy nhiên, tiến trình chạy trực tiếp trên Windows host (`msvcrt`) và container Linux (`fcntl`) không dùng chung hệ khóa qua ranh giới WSL2/NTFS — do đó **môi trường production bắt buộc phải chạy trên Linux** với ổ đĩa cục bộ Linux hoặc Docker named volume.

### B. Gieo dữ liệu ban đầu cho named volumes rỗng, dọn phiên 365 ngày & Demo sau NAT
- **Gieo dữ liệu lần đầu cho named volumes rỗng (`docker-compose.prod.yml`)**: Trước khi chạy `refresher` hoặc phục vụ đầy đủ `data_timestamp` lần đầu trên máy chủ mới, sao chép Bronze, Gold và Models vào 3 volume `prod_bronze_data`, `prod_gold_data`, `prod_models` bằng container tạm *(không cần gieo thủ công `prod_silver_data` vì `refresher` tự sinh lại toàn bộ tầng Silver từ `prod_bronze_data` ở mỗi lần chạy)*:
  ```bash
  docker run --rm -v "$(pwd)/data/raw:/src_raw:ro" -v data-platform_prod_bronze_data:/dst_raw alpine sh -c "cp -a /src_raw/. /dst_raw/"
  docker run --rm -v "$(pwd)/data/gold:/src_gold:ro" -v data-platform_prod_gold_data:/dst_gold alpine sh -c "cp -a /src_gold/. /dst_gold/"
  docker run --rm -v "$(pwd)/models:/src_m:ro" -v data-platform_prod_models:/dst_m alpine sh -c "cp -a /src_m/. /dst_m/"
  ```
- **Lịch dọn phiên người dùng không hoạt động sau 365 ngày (`purge_inactive_users`)**: `app.py` tự kích hoạt dọn mỗi 24 giờ khi có phiên mới; ngoài ra có thể chạy định kỳ qua `cron` / `systemd` độc lập:
  ```bash
  docker compose -f docker-compose.prod.yml exec -T movie-serving-api \
    python -c "import sys; sys.path.insert(0,'src/serving'); from user_store import UserStore; print('Purged:', UserStore('/app/data/user/users.db').purge_inactive_users(365))"
  ```
- **Khuyến nghị cấu hình cho buổi Demo / lớp học chung một IP NAT**: Khi nhiều máy truy cập sau cùng một địa chỉ IP NAT, nên tạm nâng các biến môi trường:
  `API_READ_RATE_LIMIT_PER_MIN=600`, `API_WRITE_RATE_LIMIT_PER_MIN=150`, `API_NEW_USERS_PER_IP_PER_HOUR=200`.

### C. Script chạy thật & Ví dụ `systemd` / `cron`
*(Lưu ý: `tools/run_refresh.sh` đã kiểm chứng chạy thực tế trong container Linux `python:3.14-slim`; cấu hình `systemd timer` và `cron` dưới đây là mẫu chuẩn, **chưa kiểm chứng trên máy chủ VPS Linux thật**.)*
```bash
# Chạy thủ công / kiểm thử trên Linux VPS (đọc TMDB_API_KEY & ADMIN_RELOAD_TOKEN từ .env, không in ra log)
chmod +x tools/run_refresh.sh
REFRESH_CRAWL_TARGET=5 ./tools/run_refresh.sh
```

**Ví dụ `systemd` (`/etc/systemd/system/movie-lakehouse-refresh.service`):**
```ini
[Unit]
Description=Movie Lakehouse Scheduled Refresh & Hot Reload
After=network-online.target docker.service

[Service]
Type=oneshot
User=appuser
WorkingDirectory=/opt/data-platform
EnvironmentFile=/opt/data-platform/.env
ExecStart=/opt/data-platform/tools/run_refresh.sh
```

**Ví dụ `systemd timer` (`/etc/systemd/system/movie-lakehouse-refresh.timer`):**
```ini
[Unit]
Description=Weekly Movie Lakehouse Refresh (Sunday 03:00 UTC)

[Timer]
OnCalendar=Sun *-*-* 03:00:00 UTC
Persistent=true

[Install]
WantedBy=timers.target
```

**Ví dụ `cron` (thay thế nếu không dùng systemd):**
```cron
0 3 * * 0 /opt/data-platform/tools/run_refresh.sh >> /var/log/movie-refresh.log 2>&1
```

### D. Giám sát tuổi dữ liệu & Rollback
- Endpoint `GET /api/health` trả về `data_age_seconds` (tuổi dữ liệu tính từ `last_refresh_success_at` hoặc `gold_manifest.json`), `last_refresh_success_at`, và `last_refresh_status`.
- Xem danh sách & Rollback phiên bản mô hình:
  ```bash
  python src/models/model_registry.py --list
  python src/models/model_registry.py --rollback <version_id>
  ```
