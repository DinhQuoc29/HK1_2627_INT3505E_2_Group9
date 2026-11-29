# Quản lý vòng đời API: phiên bản, tương thích, phát hành và vận hành

Áp dụng nội dung bài B9 (API Versioning) và B10 (Service Operation) cho E-Market API.

## 1. Chiến lược phiên bản

| Quyết định | Lựa chọn | Lý do |
| --- | --- | --- |
| Cách truyền phiên bản | **URI path** (`/api/v1`, `/api/v2`) | Consumer chính là trình duyệt và mobile; dễ debug, dễ cache, dễ định tuyến ở nginx/gateway, Swagger hiển thị rõ |
| Phiên bản đặc tả | `info.version` theo semver (hiện **1.2.0**) | Tăng MINOR khi thêm endpoint/trường tùy chọn, PATCH khi sửa mô tả/lỗi không đổi hợp đồng |
| Khi nào ra phiên bản đường dẫn mới | Chỉ khi có thay đổi **phá vỡ tương thích** | Thay đổi bổ sung giữ nguyên `/api/v1` để client cũ không phải sửa |
| Thời gian hỗ trợ song song | Tối thiểu **6 tháng** từ khi deprecated tới sunset | Đủ cho 1–2 chu kỳ phát hành app mobile |

### Phân loại thay đổi

| Thay đổi | Loại | Ví dụ trong dự án |
| --- | --- | --- |
| Thêm endpoint mới | Bổ sung | `GET /recommendations/home`, `POST /events`, `/admin/categories` (1.1 → 1.2) |
| Thêm trường mới trong response | Bổ sung | `source`, `fallback_reason` trong danh sách gợi ý |
| Thêm tham số query tùy chọn | Bổ sung | `max_price` cho gợi ý |
| Đổi kiểu/tên trường, xóa trường | **Phá vỡ** | `price: 189000` → `price: {amount, currency}` (v2) |
| Đổi cách phân trang | **Phá vỡ** | `has_more` → `next_page` (v2) |
| Thêm giá trị enum mà client phải xử lý | Phá vỡ (với client strict) | Thêm trạng thái đơn mới — cần ra kèm tài liệu và cờ tính năng |
| Siết validation đầu vào | Phá vỡ | Ví dụ giảm `limit` tối đa từ 50 xuống 20 |

`tests/test_openapi_contract.py` và `tests/test_response_schemas.py` chặn thay đổi vô tình: route nào có trong code mà
không có trong spec (hoặc ngược lại), hay response thật lệch schema, CI sẽ đỏ.

## 2. Kịch bản v1 → v2: Catalog công khai

**Động lực.** Chuẩn bị bán đa tiền tệ và cho client mobile biết số lượng còn lại mà không phải gọi thêm. Hai thay đổi
không thể làm tương thích ngược trong v1: đổi kiểu `price` và cách phân trang.

| | v1 (deprecated) | v2 |
| --- | --- | --- |
| Endpoint | `GET /api/v1/products`, `GET /api/v1/products/{id}` | `GET /api/v2/products`, `GET /api/v2/products/{id}` |
| Giá | `"price": 189000` | `"price": {"amount": 189000, "currency": "VND"}` |
| Tình trạng hàng | `in_stock`, `available_quantity` | `availability: {in_stock, quantity}` |
| Phân trang | `{items, has_more}` | `{items, page, next_page}` |
| Logic nghiệp vụ | Dùng chung `catalog/storefront.py` | Dùng chung — v2 chỉ là lớp biểu diễn (`catalog/v2.py`) |

**Mốc thời gian.**

| Ngày | Sự kiện |
| --- | --- |
| 01/12/2026 | Phát hành v2; v1 trả `Deprecation: @1796083200`, `Sunset: Wed, 30 Jun 2027 00:00:00 GMT`, `Link: </api/v2/products>; rel="successor-version"` |
| 01/12/2026 | Web client của nhóm chuyển sang v2 (lớp chuyển đổi trong `apps/web/src/shared/api/client.ts`) |
| 01/03/2027 | Nhắc lần 2 tới consumer còn gọi v1 (dựa trên metric) |
| 01/06/2027 | v1 trả thêm cảnh báo trong body log; brownout thử 1 giờ/tuần |
| 30/06/2027 | Sunset: v1 trả `410 Gone` kèm link tài liệu migration |

**Theo dõi tiến độ di chuyển.** Mỗi lần gọi endpoint deprecated tăng metric
`deprecated_api_calls_total{route=...}` (xem `/metrics`). Khi metric về 0 trong 30 ngày liên tiếp mới gỡ v1 sớm hơn hạn.

**Hướng dẫn migration cho consumer.**
1. Đổi base path catalog từ `/api/v1/products` sang `/api/v2/products` (tham số query giữ nguyên).
2. Đọc `price.amount` thay cho `price`; hiển thị theo `price.currency`.
3. Đọc `availability.in_stock` (danh sách) và `availability.quantity` (chi tiết).
4. Thay `has_more` bằng `next_page !== null`; gọi trang sau bằng `?page={next_page}`.
5. Các API khác (giỏ hàng, checkout, đơn) vẫn ở `/api/v1`, không đổi.

**Thông báo consumer.** Changelog trong README và mô tả OpenAPI, header chuẩn trên từng response, email/issue tới đội
dùng API, và mục "deprecated" hiển thị gạch ngang trong Swagger UI.

## 3. Quy trình phát hành

```
feature branch ──PR──▶ CI (spectral, pytest+coverage, vitest+build, newman, docker build) ──review──▶ main
      main ──tag vX.Y.Z──▶ build image (sha + tag) ──▶ staging (rolling) ──smoke/newman──▶ production
```

| Bước | Công cụ | Điều kiện qua |
| --- | --- | --- |
| Lint hợp đồng | Spectral (`.spectral.yaml`) | 0 lỗi |
| Unit/integration/contract/security | pytest trên Postgres thật | 100% pass, coverage ≥ 90% |
| Frontend | `tsc`, Vitest, `vite build` | 100% pass |
| End-to-end API | Newman với Postman collection | 0 assertion lỗi |
| Image | `docker build` (multi-stage, non-root) | build thành công |
| Triển khai | Rolling update (2 worker), healthcheck `/readyz` | Instance mới `ready` mới nhận traffic |
| Sau triển khai | Newman trên staging + theo dõi p95/5xx 30 phút | Không vượt SLO |

Workflow nằm ở `.github/workflows/ci.yml`. Migration chạy tự động khi container khởi động (`RUN_MIGRATIONS=true`); mọi
migration phải chạy lại được (idempotent) và chỉ **thêm** (expand) — xóa/đổi cột thực hiện ở bản sau khi code mới đã
chạy ổn (expand → migrate → contract).

**Rollback.** Image gắn tag theo commit; quay về tag trước bằng `docker compose up -d` với image cũ. Vì migration chỉ
bổ sung nên schema mới vẫn tương thích với code cũ.

## 4. Vận hành và giám sát

| Tín hiệu | Nguồn | Cách dùng |
| --- | --- | --- |
| Liveness | `GET /healthz` | Tiến trình còn sống |
| Readiness | `GET /readyz` | DB trả lời và đủ migration; 503 thì load balancer ngừng gửi traffic |
| Metrics (RED) | `GET /metrics` (Prometheus, chỉ mạng nội bộ hoặc `METRICS_TOKEN`) | `http_requests_total`, `http_request_duration_seconds`, `http_requests_in_progress`, `checkouts_total{outcome}`, `recommendations_total{source,fallback_reason}`, `deprecated_api_calls_total` |
| Log | JSON một dòng/sự kiện, có `request_id` | Mỗi request một dòng `http_request` (method, route mẫu, status, duration_ms) — không ghi query, body hay token |
| Truy vết | Header `X-Request-ID` | Client gửi hoặc server sinh; nginx chuyển tiếp; dùng để tìm log của một request |

**SLI/SLO đề xuất (cửa sổ 30 ngày).**

| SLI | SLO | Error budget |
| --- | --- | --- |
| Tỷ lệ request `/api` không lỗi 5xx | ≥ 99,5% | 0,5% ≈ 3,6 giờ lỗi/tháng |
| p95 latency đọc catalog/gợi ý | < 300 ms | — |
| p95 latency `POST /checkouts` | < 800 ms | — |
| Tỷ lệ gợi ý trang chủ phải fallback vì `timeout`/`model_error` | < 5% | — |

Cảnh báo gợi ý (PromQL):
```
sum(rate(http_requests_total{status=~"5.."}[5m])) / sum(rate(http_requests_total[5m])) > 0.005
histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{route="/api/v2/products"}[5m]))) > 0.3
sum(rate(recommendations_total{fallback_reason=~"timeout|model_error"}[10m])) / sum(rate(recommendations_total{placement="home"}[10m])) > 0.05
```

## 5. Xử lý sự cố (runbook ngắn)

| Triệu chứng | Kiểm tra | Xử lý |
| --- | --- | --- |
| `/readyz` trả 503 `database: unavailable` | `docker compose ps db`, log Postgres | Khởi động lại DB; instance API tự hồi phục nhờ `pool_pre_ping` |
| `/readyz` báo `migrations: missing 00X` | `python scripts/migrate.py --status` | Chạy `python scripts/migrate.py` |
| p95 tăng đột biến ở tìm kiếm | Metric theo route, `EXPLAIN ANALYZE` | Kiểm tra chỉ mục trigram (migration 007), tăng worker |
| Nhiều gợi ý fallback `timeout` | `recommendations_total` | Tăng `RECOMMENDATION_TIMEOUT_MS` tạm thời; chạy lại `compute_popularity.py` |
| Tăng 429 | `X-RateLimit-*`, log theo IP | Xác minh có phải tấn công; điều chỉnh `API_RATE_LIMIT_PER_MINUTE` |
| Người dùng báo lỗi | Xin `X-Request-ID` từ response | Tìm log theo `request_id` |

## 6. Bảo trì sau triển khai

- Job định kỳ: `compute_popularity.py --every 15` (Phổ biến), dọn `behavior_events` cũ hơn 180 ngày.
- Mỗi quý: cập nhật dependency (pip/npm), chạy lại load test (`perf/`) và security test, xem lại SLO.
- Khi đổi hợp đồng: cập nhật `openapi.yaml` trước (design-first), để CI kiểm tra code khớp spec.
