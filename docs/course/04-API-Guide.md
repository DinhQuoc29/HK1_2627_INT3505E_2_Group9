# E-Market API – Quickstart và hướng dẫn tích hợp

Dành cho developer muốn dùng E-Market API (frontend, app di động, đối tác). Hợp đồng đầy đủ:
[openapi.yaml](../e-market/openapi.yaml), Swagger UI tại `http://127.0.0.1:8000/docs`, ReDoc tại `/redoc`.

## 1. Chạy thử trong 5 phút

```sh
cp .env.example .env                       # đặt EMARKET_JWT_SIGNING_KEY ngẫu nhiên
docker compose up -d                       # PostgreSQL + RabbitMQ (migration tự chạy lần đầu)
uv sync --locked
uv run --locked --env-file .env python -m scripts.reset_demo --yes          # schema + 3.000 sản phẩm + tài khoản demo
uv run --locked --env-file .env python -m scripts.rebuild_search_index --embeddings
uv run --locked --env-file .env uvicorn backend.discovery.search.main:app --port 8001 &
uv run --locked --env-file .env uvicorn backend.app.main:app --port 8000
```

Tài khoản demo (mật khẩu `EMARKET_DEMO_PASSWORD`, mặc định `emarket-demo-2026`, chỉ dùng cục bộ):
`admin@example.com`, `buyer@example.com`, `buyer2@example.com`, `demo.catalog.dien-tu@example.invalid` (seller).

Request đầu tiên – không cần xác thực:

```sh
curl -s 'http://127.0.0.1:8000/api/v2/products?limit=2&fields=name,price'
```

```json
{"data":[{"id":"1","name":"…","price":{"amount":249000,"currency":"VND"}}, …],
 "page":{"limit":2,"next_cursor":"cDoy"}}
```

## 2. Xác thực

| Bước | Request | Ghi chú |
|---|---|---|
| Đăng nhập | `POST /api/v1/auth/sessions` `{"email","password"}` → `201` | Body có `access_token` (JWT, 15 phút) và `user.role`; cookie `HttpOnly` chứa refresh token |
| Gọi API | `Authorization: Bearer <access_token>` | |
| Làm mới | `POST /api/v1/auth/tokens` (gửi kèm cookie) | Xoay vòng refresh token; token cũ bị vô hiệu |
| Đăng xuất | `DELETE /api/v1/auth/sessions/current` | Session bị thu hồi, access token cũ không còn dùng được |

**Quy tắc bắt buộc cho request thay đổi dữ liệu ở vùng riêng tư** (assistant, cart, checkout, orders, reviews,
seller center, admin, tài khoản): gửi header `Origin` trùng với `EMARKET_APP_ORIGIN` (chống CSRF vì refresh
token nằm trong cookie). Thiếu hoặc sai → `403 Request origin is not allowed`.

Vai trò: `buyer` (mua hàng, đánh giá), `seller` (chỉ các shop mình là thành viên), `admin`.
Admin đầu tiên tạo bằng lệnh `python -m scripts.create_staff_account --role admin …`; sau đó admin tạo
nhân sự qua `POST /api/v1/admin/users`.

## 3. Quy ước chung

| Chủ đề | Quy ước |
|---|---|
| Id | Chuỗi số thập phân (`"12"`) hoặc UUID cho phiên trò chuyện và khóa tin nhắn do client tạo |
| Tiền | v1: chuỗi VND nguyên (`"249000"`); v2: `{"amount": 249000, "currency": "VND"}` |
| Thời gian | ISO 8601 có múi giờ |
| Lỗi | `{"detail": "...", "code": "..."}`; 422 validation trả mảng vị trí lỗi |
| Phân trang | v1 catalog/search: `offset`/`next_offset`; danh sách riêng tư: `before_*_id`/`next_before_*_id`; v2: `after`/`next_cursor` |
| Truy vết | Gửi `X-Request-ID` (8–64 ký tự `[A-Za-z0-9._-]`) hoặc server tự sinh; luôn có trong response |
| Giới hạn tần suất | Đăng nhập/đăng ký 10 lần/phút/địa chỉ; báo cáo 20/phút; trợ lý 30/phút → `429` + `Retry-After` |
| Cache | Response riêng tư có `Cache-Control: no-store` |

### Mã lỗi nghiệp vụ thường gặp

| HTTP | `code` | Ý nghĩa |
|---|---|---|
| 409 | `price_changed` | Giá đã đổi; xác nhận lại với giá trong body |
| 409 | `items_unavailable` | Hết hàng/không đủ tồn kho |
| 409 | `confirmation_key_conflict` | Khóa idempotency dùng cho nội dung khác |
| 409 | `order_not_cancellable` / `order_not_dispatchable` / `order_not_shipping` | Sai trạng thái đơn |
| 409 | `review_not_allowed` / `review_exists` | Chưa giao xong / đã đánh giá |
| 409 | `listing_under_moderation` | Sản phẩm bị admin rút, seller không sửa được |
| 412 | `version_mismatch` | `If-Match` không khớp phiên bản hiện tại |
| 422 | `unknown_category` | Slug danh mục không tồn tại |

## 4. Ví dụ request/response

**Tìm kiếm có lọc**

```http
GET /api/v1/search?q=tai%20nghe%20bluetooth&max_price_vnd=500000&min_rating=4
```
```json
{"items":[{"id":"2027","name":"…Headphones…","brand":"Perytong","category_slug":"thiet-bi-am-thanh",
  "shop":{"name":"Demo Electronics Shop","province_code":"01"},"unit_price_vnd":"500000",
  "in_stock":true,"primary_image_url":"https://…"}],"next_offset":null}
```

### Trợ lý mua sắm

Đăng nhập bằng tài khoản buyer. Đặt `GROQ_API_KEY` trong tệp `.env` của backend và chạy cả API lẫn
dịch vụ tìm kiếm. Mỗi phiên lưu lịch sử hội thoại và các gợi ý để người mua có thể mở lại.

```http
POST /api/v1/assistant/sessions
Authorization: Bearer <access_token>
Origin: http://127.0.0.1:5173
Content-Type: application/json

{"session_id":"9b1edc4a-dcd7-4730-b36c-700912214986"}
```

```http
POST /api/v1/assistant/sessions/9b1edc4a-dcd7-4730-b36c-700912214986/messages
Authorization: Bearer <access_token>
Origin: http://127.0.0.1:5173
Content-Type: application/json

{"client_message_id":"13413d93-3a5b-423f-b0ee-ee09d2d7db0c",
 "content":"Tôi muốn mua áo sơ mi dưới 200 nghìn"}
```

Ví dụ khi không có sản phẩm phù hợp:

```json
{"id":"12","client_message_id":"13413d93-3a5b-423f-b0ee-ee09d2d7db0c",
 "content":"Tôi muốn mua áo sơ mi dưới 200 nghìn","status":"completed","retry_at":null,
 "created_at":"2026-12-15T09:20:00Z","updated_at":"2026-12-15T09:20:01Z",
 "reply":{"message":"I couldn't find an in-stock listing for “shirt” at or under 200,000 VND. Try a broader description or budget.","needs_clarification":false,
          "query":"shirt","max_price_vnd":"200000","suggestions":[],"interpreter":"llm"}}
```

- Dùng `GET /api/v1/assistant/sessions` để lấy danh sách phiên. Truyền `next_cursor` dưới dạng `cursor` để lấy trang tiếp theo.
- Dùng `GET /api/v1/assistant/sessions/{session_id}` để mở lại phiên. Truyền `next_before` dưới dạng `before` để đọc tin nhắn cũ hơn.
- Khi `reply.needs_clarification` là `true`, gửi câu trả lời với UUID tin nhắn mới. Backend tự tải ngữ cảnh đã lưu.
- Nếu nhận `429`, `503` hoặc mất kết nối, thử lại với UUID và nội dung tin nhắn cũ. Tuân theo `Retry-After` nếu có. Nếu nhận `409` do phiên còn lượt đang xử lý, mở lại phiên để kiểm tra trạng thái.
- Sau khi thiết lập khóa Groq, chạy thư mục Postman **02 Authentication**, rồi **Assistant sessions (optional)** với biến `runAssistant=true`.

Để thử gợi ý trang phục, gửi tin nhắn `Gợi ý trang phục đi biển dưới 1 triệu, để đi dạo và ăn tối. Tôi đã có mũ rơm.` với UUID mới. `reply.outfits` chứa tối đa hai phương án. Mỗi phương án có `subtotal_vnd` cho tổng giá sản phẩm trước phí giao hàng và `missing` cho các món còn thiếu. Dùng `option` và ID của lượt trả lời để tạo hoặc mở lại ảnh của phương án:

```http
POST /api/v1/assistant/sessions/{session_id}/exchanges/{exchange_id}/outfits/{option}/preview
Authorization: Bearer <access_token>
Origin: http://127.0.0.1:5173
```

API trả về `image_base64` và `media_type`. Gọi `GET` cùng đường dẫn để xem ảnh đã lưu. Ảnh cần cấu hình Cloudflare Workers AI trên backend. Người mua vẫn có thể dùng các gợi ý và giỏ hàng khi tính năng tạo ảnh tạm thời không khả dụng.

**Seller cập nhật giá an toàn**

```http
GET /api/v1/shops/1/products/3001          → 200, ETag: "1"
PATCH /api/v1/shops/1/products/3001
If-Match: "1"
Origin: http://127.0.0.1:5173
Content-Type: application/json

{"unit_price_vnd":"320000"}                → 200, ETag: "2"
```
Gửi lại `If-Match: "1"` → `412 {"detail":"…","code":"version_mismatch"}`.

## 5. Workflow tích hợp mẫu: đặt hàng từ một app bên ngoài

1. `POST /auth/sessions` → lưu `access_token`.
2. `GET /api/v2/products?fields=name,price,availability` → hiển thị; `GET /api/v1/products/{id}` khi mở chi tiết.
3. `POST /cart/items {"product_id","quantity"}`; `GET /cart` để lấy giá hiện tại theo shop.
4. Sinh `confirmation_key = uuid4()` **một lần**. Gửi `POST /checkouts` với khóa này, `items`, `delivery`, `payment_method` (`cod` hoặc `vnpay`) và `shipping_fees` gồm `shop_id`, `shipping_fee_vnd` lấy từ `group.shop.id`, `group.cod_shipping_fee_vnd`.
   - Khi nhận `201`, lưu `checkout_id`. Nếu mất kết nối, gửi lại y nguyên để nhận `200` và biên nhận.
   - Khi nhận `409 price_changed` hoặc `shipping_fee_changed`, hiển thị giá mới và tạo khóa mới sau khi người dùng xác nhận.
   - Nếu thiếu `payment_method` hoặc gửi `simulated`, API trả `422`.
5. Theo dõi `GET /orders/{order_id}`. COD đi từ `placed` → `confirmed` → `shipping` → `delivered`. Với VNPay sandbox, mở `payment_url` và chờ hệ thống xác minh thanh toán để chuyển từ `awaiting_payment` sang `paid` trước khi gửi hàng.
6. Người mua có thể gửi `POST /reviews` khi đơn COD ở trạng thái `delivered` hoặc đơn trả trước ở trạng thái `completed`.

Toàn bộ workflow (kèm seller và admin) có sẵn trong [Postman collection](../postman/E-Market.postman_collection.json):

```sh
npx newman run docs/postman/E-Market.postman_collection.json -e docs/postman/E-Market.local.postman_environment.json
```
