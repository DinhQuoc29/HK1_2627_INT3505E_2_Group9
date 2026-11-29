# E-commerce application with AI integrated

In this project, we build a e-commerce application. This system will be integrated with an AI component which is the recommendation system.

## Cấu trúc

| Thư mục | Nội dung |
| --- | --- |
| `apps/backend` | API FastAPI + PostgreSQL (xem [apps/backend/README.md](apps/backend/README.md)) |
| `apps/web` | Giao diện React + Vite + Tailwind (xem [apps/web/README.md](apps/web/README.md)) |
| `docs` | Tài liệu thiết kế (DB, yêu cầu, đặc tả) và tài liệu nộp bài (xem mục *Tài liệu* bên dưới) |
| `docs/postman` | Postman collection + environment cho Newman (luồng nghiệp vụ chính, ca lỗi, phân quyền) |
| `perf` | Kịch bản kiểm thử tải Locust và kết quả đo |
| `ml` | Thí nghiệm xếp hạng tìm kiếm (BM25, E5) và đánh giá offline |
| `docker-compose.yml` | PostgreSQL 16 (dev) và toàn bộ hệ thống trong container (db + backend + web) |
| `../.github/workflows/ci.yml` | CI: lint OpenAPI, test backend/frontend, Newman, build Docker |

## Tính năng chính

- **Người mua**: tìm kiếm không dấu có lọc giá/thương hiệu/tỉnh, gợi ý trang chủ cá nhân hóa theo ngân sách, sản phẩm
  tương tự, Đang thịnh hành, giỏ hàng nhiều shop, checkout một lần (tách đơn theo shop, thanh toán giả lập, chống đặt
  trùng bằng `Idempotency-Key`), theo dõi/hủy đơn, đánh giá sau khi nhận hàng, tắt cá nhân hóa.
- **Người bán**: nộp hồ sơ mở shop, quản lý sản phẩm và tồn kho, xử lý đơn, thống kê.
- **Quản trị**: duyệt người bán, quản lý người dùng, cây danh mục, ẩn đánh giá.
- **Gợi ý (AI)**: model nội dung `content-v1` học sở thích từ lịch sử xem/giỏ/mua; ưu tiên kết quả model tính sẵn
  (`user_recommendations`); fallback danh sách Phổ biến khi khách, người mới, tắt cá nhân hóa, quá 300 ms hoặc lỗi.
- **Vận hành**: `/healthz`, `/readyz`, `/metrics` (Prometheus), log JSON có `request_id`, header bảo mật, rate limit,
  API v2 cho catalog với `Deprecation`/`Sunset` trên v1.

## Chạy dự án

Cần: Docker, Python 3.12+, Node.js 20+. Các lệnh chạy từ thư mục `e-commerce/`.

### 1. Cấu hình (chỉ lần đầu)
```bash
cp .env.example .env
```
Mở `.env` và điền:
- `JWT_SECRET_KEY`: chuỗi ≥ 32 ký tự. Sinh bằng `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.
- Nếu cổng 5432 đã bị chiếm, đổi `POSTGRES_PORT` và cổng trong `DATABASE_URL` cho cùng một giá trị (ví dụ 5433).

### 2. Cơ sở dữ liệu
```bash
docker compose up -d db
```
Lần đầu Postgres tự chạy `apps/backend/migrations/*.sql`. Các lần sau, áp migration mới bằng
`cd apps/backend && .venv/bin/python scripts/migrate.py` (`--status` để xem đã áp tới đâu).

**Dữ liệu demo** (sau khi cài backend ở bước 3), một lệnh dựng catalog ~1.850 sản phẩm thật, 45 ngày hoạt động giả lập,
độ phổ biến và tài khoản 3 vai trò:
```bash
cd apps/backend && .venv/bin/python scripts/demo_reset.py          # thêm --wipe để xóa sạch và dựng lại từ đầu
```

| Vai trò | Email | Mật khẩu |
| --- | --- | --- |
| Admin | `admin@test.com` | `123456` |
| Seller (shop "Test Shop") | `seller@test.com` | `123456` |
| Buyer | `buyer@test.com` | `123456` |

Mật khẩu đơn giản chỉ dành cho DB local. Seller của catalog Tiki: `seller.tiki<id>@example.com` / `Seller12345`;
người mua giả lập: `buyer.sim0001@example.com` / `Buyer12345`.

### 3. Backend (cổng 5000)
```bash
cd apps/backend
python3 -m venv .venv                       # chỉ lần đầu
.venv/bin/pip install -r requirements.txt   # chỉ lần đầu
cd src && ../.venv/bin/uvicorn app:create_app --factory --port 5000 --reload
```
Kiểm tra: <http://localhost:5000/healthz>. Tài liệu API (Swagger UI): <http://localhost:5000/api/v1/docs>.

### 4. Frontend (cổng 5173)
Mở terminal khác:
```bash
cd apps/web
npm install        # chỉ lần đầu
npm run dev
```
Mở <http://localhost:5173>. Vite tự chuyển `/api` sang backend cổng 5000, nên **chạy backend trước**.

### Đăng nhập Google / Facebook (tùy chọn)
Nút Google/Facebook chỉ hoạt động khi có ID của nhà cung cấp. Cách tạo và điền ID: mục *Bật đăng nhập Google / Facebook* trong [apps/backend/README.md](apps/backend/README.md). Kiểm tra cấu hình: `cd apps/backend && .venv/bin/python scripts/check_social_config.py`. Hãy mở bằng `localhost:5173` (không dùng `127.0.0.1`).

### Chạy toàn bộ bằng Docker (thay cho bước 2–4)
```bash
docker compose up -d --build                                  # db + backend + web
docker compose exec backend python scripts/demo_reset.py      # dữ liệu demo
```
Web: <http://localhost:8080> · Swagger: <http://localhost:8080/api/v1/docs>. Backend tự áp migration khi khởi động.

### Test
```bash
cd apps/backend && .venv/bin/python -m pytest -q --cov=src tests   # cần Postgres; dùng DB riêng <tên DB>_test
cd apps/web && npm test && npm run typecheck
npx newman run docs/postman/E-Market.postman_collection.json -e docs/postman/local.postman_environment.json
npx @stoplight/spectral-cli lint apps/backend/openapi.yaml --ruleset .spectral.yaml
```
Kiểm thử tải: xem [perf/README.md](perf/README.md).

### Tài liệu
| Tài liệu | Nội dung |
| --- | --- |
| [docs/API_Guide.md](docs/API_Guide.md) | Quickstart cho developer, xác thực, luồng tích hợp mẫu, quy ước |
| [docs/API_Design_Patterns.md](docs/API_Design_Patterns.md) | Idempotency-Key, chuyển trạng thái bằng tài nguyên con, problem+json, fallback gợi ý |
| [docs/API_Lifecycle.md](docs/API_Lifecycle.md) | Versioning, kịch bản v1 → v2, deprecation, phát hành, giám sát, SLO, runbook |
| [docs/Test_Report.md](docs/Test_Report.md) | Kết quả test, coverage, lỗi đã sửa |
| [docs/Performance_Report.md](docs/Performance_Report.md) | Kiểm thử tải, p50/p95, vấn đề hiệu năng và cải tiến |
| [docs/Security_Review.md](docs/Security_Review.md) | Đối chiếu OWASP API Top 10, bằng chứng test, rủi ro còn lại |
| [docs/Progress.md](docs/Progress.md) | Trạng thái từng yêu cầu và đối chiếu mốc T12–T15 |

### Dừng và đặt lại
- Dừng backend/frontend: `Ctrl+C` ở từng terminal. Nếu bị kẹt cổng: `fuser -k 5000/tcp 5173/tcp`.
- Dừng Postgres (giữ dữ liệu): `docker compose stop db`.
- Xóa dữ liệu và chạy lại migration: `docker compose down -v && docker compose up -d db`.

### Sự cố thường gặp
| Triệu chứng | Cách xử lý |
| --- | --- |
| `JWT_SECRET_KEY phải có ít nhất 32 ký tự` | Điền `JWT_SECRET_KEY` trong `.env` |
| Backend báo lỗi kết nối DB | Postgres chưa chạy hoặc `DATABASE_URL` sai cổng so với `POSTGRES_PORT` |
| `address already in use` | Cổng 5000/5173 đang bị chiếm: `fuser -k 5000/tcp 5173/tcp` |
| Đăng nhập báo lỗi mạng | Chưa chạy backend, hoặc backend không ở cổng 5000 |
| Sửa `apps/web/.env` mà không thấy đổi | Restart `npm run dev` (Vite chỉ đọc `.env` lúc khởi động) |
| `/readyz` báo `migrations: missing ...` | `cd apps/backend && .venv/bin/python scripts/migrate.py` |
| Trang chủ chỉ hiện "sản phẩm phổ biến" | Bình thường với khách/tài khoản mới; xem vài sản phẩm rồi quay lại để có gợi ý riêng |
