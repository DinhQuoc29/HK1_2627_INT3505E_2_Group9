# Hướng dẫn sử dụng E-Market API (Quickstart cho developer)

Tài liệu dành cho developer tích hợp với E-Market API: web/mobile client hoặc dịch vụ đối tác. Đặc tả đầy đủ nằm ở
[`apps/backend/openapi.yaml`](../apps/backend/openapi.yaml) (OpenAPI 3.0.3, 70 operation) và Swagger UI tại
`/api/v1/docs`.

## 1. Giá trị cho người dùng API

| Consumer | Dùng API để | Endpoint chính |
| --- | --- | --- |
| Web/mobile người mua | Tìm kiếm, xem gợi ý theo ngân sách, mua từ nhiều shop trong một lần, theo dõi đơn, đánh giá | `/api/v2/products`, `/recommendations/home`, `/cart`, `/checkouts`, `/orders` |
| Kênh người bán | Quản lý sản phẩm, tồn kho, xử lý đơn, thống kê | `/shops/me/*`, `/products/{id}/inventory`, `/orders/{id}/shipment` |
| Quản trị | Duyệt người bán, quản lý người dùng, danh mục, kiểm duyệt đánh giá | `/admin/*`, `/reviews/{id}/visibility` |
| Đối tác phân tích/ML | Gửi sự kiện hành vi, đọc kết quả gợi ý đã ghi log | `/events`, bảng `recommendation_requests` |

Chỉ số thành công đề xuất: tỷ lệ checkout thành công (`checkouts_total{outcome="created"}`), CTR của gợi ý
(click/impression theo `rec_request_id`), p95 latency < 300 ms, tỷ lệ lỗi 5xx < 0,5%.

## 2. Bắt đầu trong 5 phút

```bash
cd e-commerce
cp .env.example .env                      # điền JWT_SECRET_KEY (>= 32 ký tự)
docker compose up -d --build              # db + backend + web
docker compose exec backend python scripts/demo_reset.py   # dữ liệu demo + tài khoản 3 vai trò
open http://localhost:8080                # web; API: http://localhost:8080/api/v1/docs
```

Tài khoản demo (chỉ môi trường local): `admin@test.com`, `seller@test.com`, `buyer@test.com`, mật khẩu `123456`.

## 3. Xác thực

```bash
BASE=http://localhost:8080
# Đăng nhập: access token 15 phút trong body, refresh token trong cookie HttpOnly
TOKEN=$(curl -s -c cookies.txt -X POST $BASE/api/v1/auth/sessions \
  -H 'Content-Type: application/json' -d '{"email":"buyer@test.com","password":"123456"}' | jq -r .access_token)

curl -s $BASE/api/v1/users/me -H "Authorization: Bearer $TOKEN"

# Làm mới khi nhận 401 token-expired (refresh token được xoay vòng: lưu lại cookie mới)
curl -s -b cookies.txt -c cookies.txt -X POST $BASE/api/v1/auth/tokens

# Đăng xuất: phiên bị thu hồi ngay, access token cũ cũng hết hiệu lực
curl -s -X DELETE $BASE/api/v1/auth/sessions/current -H "Authorization: Bearer $TOKEN"
```

| Vai trò | Lấy được bằng |
| --- | --- |
| `buyer` | `POST /api/v1/users` (tự đăng ký) hoặc Google/Facebook |
| `seller` | Buyer đã xác minh email gửi `POST /seller-applications`, admin duyệt |
| `admin` | Chỉ tạo bằng `scripts/create_admin.py` (không có API tự đăng ký) |

## 4. Luồng tích hợp mẫu: tìm → gợi ý → mua → theo dõi

```bash
# 1. Tìm sản phẩm (v2: giá là Money)
curl -s "$BASE/api/v2/products?q=binh%20giu%20nhiet&max_price=300000&limit=5"

# 2. Gợi ý trang chủ trong ngân sách 200.000đ (cá nhân hóa nếu có token)
curl -s "$BASE/api/v1/recommendations/home?limit=8&max_price=200000" -H "Authorization: Bearer $TOKEN"

# 3. Thêm vào giỏ (giỏ gom nhiều shop)
curl -s -X POST $BASE/api/v1/cart/items -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"product_id":"<id>","quantity":2}'

# 4. Xác nhận mua: client tự sinh Idempotency-Key, gửi lại cùng key khi mất mạng sẽ nhận kết quả cũ (200)
curl -s -X POST $BASE/api/v1/checkouts -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" -H 'Content-Type: application/json' -d '{
    "items":[{"product_id":"<id>","quantity":2,"expected_unit_price":189000}],
    "shipping":{"name":"Nguyễn An","phone":"0912345678","address":"144 Xuân Thủy, Hà Nội"}}'

# 5. Theo dõi / hủy đơn
curl -s "$BASE/api/v1/orders?limit=10" -H "Authorization: Bearer $TOKEN"
curl -s -X POST $BASE/api/v1/orders/<order_id>/cancellation -H "Authorization: Bearer $TOKEN"
```

Kết quả checkout: một đơn cho mỗi shop, một thanh toán giả lập với phân bổ cho từng đơn. Các xung đột có cấu trúc:

| HTTP | `type` | Client nên làm |
| --- | --- | --- |
| 409 | `/problems/price-changed` | Hiển thị `changes[].current_unit_price`, người mua xác nhận lại |
| 409 | `/problems/insufficient-stock` | Cập nhật số lượng theo `products[].available` |
| 409 | `/problems/cart-changed` | Tải lại giỏ rồi gửi lại |
| 409 | `/problems/idempotency-key-conflict` | Cùng key nhưng nội dung khác: sinh key mới |

## 5. Gửi sự kiện hành vi (cho gợi ý)

```bash
curl -s -X POST $BASE/api/v1/events -H "Authorization: Bearer $TOKEN" -H "X-Session-Id: <uuid lưu ở client>" \
  -H 'Content-Type: application/json' -d '{"events":[
    {"client_event_id":"<uuid>","event_type":"product_view","product_id":"<id>","dwell_ms":5400},
    {"client_event_id":"<uuid>","event_type":"click","product_id":"<id>","rec_request_id":"<request_id của danh sách gợi ý>","placement":"home","position":2}]}'
```

Gom tối đa 50 sự kiện/lô. Server trả `202` kể cả khi người dùng đã tắt cá nhân hóa (khi đó `stored = 0`).

## 6. Quy ước chung

- **Lỗi**: mọi lỗi là `application/problem+json` (RFC 9457); lỗi dữ liệu 422 có `errors[{field, message}]`.
- **Phân trang**: danh sách đơn/đánh giá/admin dùng cursor `?limit=&cursor=` → `{items, next_cursor}`; catalog v2 dùng
  `?page=&limit=` → `{items, page, next_page}`.
- **Tiền**: số nguyên VND (v2: `{amount, currency}`).
- **Giới hạn tốc độ**: 600 request/phút/người dùng (hoặc IP), đăng nhập/đăng ký 20/phút/IP. Đọc `X-RateLimit-Remaining`;
  khi 429 chờ theo `Retry-After`.
- **Truy vết**: gửi `X-Request-ID` của riêng bạn (8–64 ký tự) hoặc dùng giá trị server trả về khi báo lỗi.
- **Phiên bản**: xem [API_Lifecycle.md](API_Lifecycle.md). Endpoint deprecated trả header `Deprecation`, `Sunset`, `Link`.

## 7. Công cụ

| Công cụ | Lệnh |
| --- | --- |
| Swagger UI | `http://localhost:5000/api/v1/docs` (dev) hoặc `http://localhost:8080/api/v1/docs` (Docker) |
| Postman | Import `docs/postman/E-Market.postman_collection.json` + `local.postman_environment.json` |
| Newman | `npx newman run docs/postman/E-Market.postman_collection.json -e docs/postman/local.postman_environment.json` |
| Mock server | `npx @stoplight/prism-cli mock apps/backend/openapi.yaml -p 4010` |
| Lint đặc tả | `npx @stoplight/spectral-cli lint apps/backend/openapi.yaml --ruleset .spectral.yaml` |

## 8. Hướng phát triển

- SDK TypeScript/Python sinh từ OpenAPI (đã có `operationId` cho mọi operation).
- Webhook `order.status_changed` cho đối tác vận chuyển; API key cho đối tác server-to-server.
- Nếu mở public: gói miễn phí (600 req/phút), gói đối tác (hạn mức cao + webhook), tính theo số đơn qua API.
