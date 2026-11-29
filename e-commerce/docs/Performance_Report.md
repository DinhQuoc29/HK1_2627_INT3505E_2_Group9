# Báo cáo kiểm thử hiệu năng

Thực hiện ngày 29/11/2026 bằng Locust 2.47 theo bài B8. Cách chạy lại: [perf/README.md](../perf/README.md).
Số liệu gốc: `perf/results/*_stats.csv`, báo cáo HTML: `perf/results/*.html`.

## 1. Điều kiện thực nghiệm

| Hạng mục | Giá trị |
| --- | --- |
| Máy | Linux, 16 CPU, 15 GB RAM; Locust, API và PostgreSQL cùng máy (localhost) |
| API | FastAPI + Uvicorn, **4 worker**, tắt access log và rate limit (chỉ khi đo) |
| CSDL | PostgreSQL 16 (Docker), pool SQLAlchemy mặc định (5 + 10 overflow mỗi worker) |
| Dữ liệu | 1.853 sản phẩm, 252 shop, ~1.050 người dùng, ~227.000 sự kiện hành vi, ~1.200 đơn (catalog Tiki + giả lập 45 ngày) |
| Workload | 80% *Browser*: tìm kiếm (4), xem chi tiết + tương tự + gửi sự kiện (3), trang chủ Phổ biến/gợi ý/danh mục (2); nghỉ 0,5–2 s. 20% *Buyer*: gợi ý cá nhân hóa theo ngân sách (3), tìm → thêm giỏ → checkout (1), xem đơn (1); nghỉ 1–3 s |
| Mức tải | **50** người dùng (tăng 10/s) và **200** người dùng (tăng 20/s), mỗi lượt **90 giây** |

409 khi checkout (đổi giá/hết hàng do nhiều người mua cùng lúc) được tính là kết quả nghiệp vụ hợp lệ, không phải lỗi.

## 2. Kết quả trước khi tối ưu

| Mức tải | Request | Lỗi | p50 | p95 | p99 | Max | Thông lượng |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 50 người dùng | 6.087 | 0 (0%) | 22 ms | 94 ms | 150 ms | 497 ms | 68,2 req/s |
| 200 người dùng | 19.900 | 0 (0%) | 130 ms | 510 ms | 790 ms | 1.414 ms | 222,5 req/s |

Endpoint chậm nhất ở 200 người dùng: tìm kiếm `GET /api/v2/products?q` p50 210 ms / p95 440 ms (nhiều request nhất,
45 req/s), gợi ý cá nhân hóa p95 950 ms, checkout p95 990 ms. Endpoint rất nhẹ như `GET /categories` cũng lên p95 250 ms
→ dấu hiệu tài nguyên chung (CPU của Postgres) bị chiếm.

## 3. Vấn đề hiệu năng tìm thấy

`EXPLAIN ANALYZE` câu truy vấn tìm kiếm "tai nghe": **47 ms** thời gian thực thi cho mỗi request. Nguyên nhân: bộ xếp
hạng theo luật so khớp không dấu bằng biểu thức
`replace(regexp_replace(normalize(lower(description), NFD), ...))` — Postgres phải bỏ dấu **toàn bộ mô tả của mọi
sản phẩm** (cùng thương hiệu và tên danh mục) ở mỗi lần tìm. Chi phí tăng tuyến tính theo số sản phẩm và độ dài mô tả,
và chiếm CPU dùng chung với mọi truy vấn khác.

## 4. Giải pháp

Migration [`007_search_normalized_columns.sql`](../apps/backend/migrations/007_search_normalized_columns.sql):

- Thêm cột `GENERATED ALWAYS ... STORED` `products.brand_normalized`, `products.description_normalized`,
  `categories.name_normalized`: Postgres tự tính một lần khi ghi (seller sửa sản phẩm vẫn đúng, không đổi code ghi).
- Chỉ mục GIN `pg_trgm` trên `name_normalized`, `description_normalized` cho `LIKE '%từ%'`.
- Bộ xếp hạng (`discovery/search/rule_ranker.py`) đọc cột đã chuẩn hóa thay vì tính lại.

Kết quả truy vấn đơn lẻ: **47 ms → 17 ms**. Toàn bộ 191 test backend vẫn đạt (thứ tự xếp hạng không đổi).

## 5. Kết quả sau khi tối ưu

| Mức tải | p50 | p95 | p99 | Max | Thông lượng | Lỗi |
| --- | --- | --- | --- | --- | --- | --- |
| 50 người dùng | 22 → **19 ms** | 94 → **45 ms** | 150 → **86 ms** | 497 → 398 ms | 68,2 → 70,4 req/s | 0 |
| 200 người dùng | 130 → **57 ms** | 510 → **240 ms** | 790 → **380 ms** | 1.414 → 764 ms | 222,5 → **252,7 req/s** | 0 |

Theo endpoint, 200 người dùng (p50 / p95, ms):

| Endpoint | Trước | Sau |
| --- | --- | --- |
| `GET /api/v2/products?q` (tìm kiếm) | 210 / 440 | **56 / 160** |
| `GET /api/v2/products/{id}` | 81 / 320 | 43 / 160 |
| `GET /products/{id}/similar` | 170 / 600 | 99 / 310 |
| `GET /recommendations/home` (buyer, cá nhân hóa) | 290 / 950 | 110 / 400 |
| `GET /recommendations/home` (khách) | 110 / 530 | 66 / 250 |
| `GET /recommendations/popular` | 120 / 520 | 69 / 260 |
| `POST /cart/items` | 200 / 720 | 67 / 270 |
| `POST /checkouts` | 300 / 990 | 130 / 370 |
| `POST /events` | 69 / 380 | 34 / 160 |
| `POST /users` (bcrypt, cố ý chậm) | 620 / 960 | 470 / 590 |

Thông lượng tăng ít hơn latency vì Locust là mô hình vòng kín (mỗi người dùng nghỉ 0,5–3 s giữa các thao tác): khi
latency giảm, số request chỉ tăng theo phần thời gian chờ được rút ngắn.

## 6. Kết luận và hướng cải tiến tiếp

- Ở 200 người dùng đồng thời, API đạt **p95 240 ms < SLO 300 ms**, không có lỗi, kể cả checkout khóa dòng đồng thời.
- `POST /users` chậm là do bcrypt (chủ động chống dò mật khẩu), không cần tối ưu.
- Điểm nghẽn tiếp theo: gợi ý cá nhân hóa (p95 400 ms) và sản phẩm tương tự (310 ms). Hướng xử lý: tính sẵn
  `product_similarities`/`user_recommendations` bằng job (bảng đã có, service đã ưu tiên đọc), cache danh sách Phổ biến
  trong bộ nhớ 60 giây, tăng pool kết nối khi tăng số worker.
- Hạn chế của thực nghiệm: Locust, API và DB chạy chung một máy nên cạnh tranh CPU; kết quả mang tính so sánh trước/sau.
