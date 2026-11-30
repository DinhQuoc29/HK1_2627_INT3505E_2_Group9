# Báo cáo kiểm thử – Tuần 13

**Nhóm 9 · E-Market API**

| Mục | Giá trị |
| --- | --- |
| Ngày chạy | 30/11/2026 |
| Môi trường | Windows, Python venv, PostgreSQL 16 (Docker), backend FastAPI tại `http://localhost:5000` |
| Công cụ | pytest + FastAPI TestClient (backend), Postman collection + Newman (API end-to-end) |

## 1. Tổng hợp

| Bộ kiểm thử | Phạm vi | Kết quả | Trạng thái |
| --- | --- | --- | --- |
| pytest (backend) | Unit + integration trên PostgreSQL thật | **191 passed**, 0 failed, 107 s | ✅ Đạt |
| Newman (Postman) | 55 request, 10 thư mục nghiệp vụ | **55/55 request, 282/282 assertion đạt**, 7,4 s | ✅ Đạt |

## 2. Kiểm thử tự động backend (pytest)

### 2.1. Lệnh chạy

```powershell
cd e-commerce\apps\backend
.venv\Scripts\python -m pytest -q tests
```

Test dùng database riêng `<tên DB>_test`. File `conftest.py` tự tạo và migrate database này, nên dữ liệu demo không bị ảnh hưởng.

### 2.2. Kết quả

```
191 passed, 22 warnings in 107.37s (0:01:47)
```

22 warning là cảnh báo deprecation của thư viện và không làm test thất bại:
- `StarletteDeprecationWarning`: `starlette.testclient` dùng `httpx`.
- `SADeprecationWarning`: SQLAlchemy 2.1 không khuyến khích `Result.tuples()` (`orders/checkout.py:64`, `orders/repository.py:89`).

### 2.3. Nội dung được kiểm thử

| Nhóm | File test | Nội dung chính |
| --- | --- | --- |
| Xác thực | `test_auth_api.py`, `test_email_flows.py` | Đăng ký, đăng nhập, sai mật khẩu, refresh token xoay vòng, đăng xuất thu hồi phiên |
| Phân quyền | `test_roles_api.py`, `test_security.py` | Kiểm tra vai trò, chặn truy cập dữ liệu của người khác (BOLA), mass assignment, token giả |
| Catalog, shop, tồn kho | `test_catalog_api.py`, `test_shops_api.py`, `test_admin_catalog_api.py` | Tìm kiếm và lọc, CRUD sản phẩm của seller, cây danh mục, tồn kho theo chủ shop |
| Giỏ hàng, checkout, đơn | `test_checkout_api.py` | Checkout idempotent, giá thay đổi, hủy đơn hoàn kho và hoàn tiền đúng một lần |
| Database | `test_entities.py`, `test_schema_sync.py` | Ràng buộc DB, model khớp với migration |
| API contract | `test_openapi_contract.py`, `test_response_schemas.py` | Route trong code khớp `openapi.yaml`, response thật khớp schema, lỗi dạng problem+json |

## 3. Kiểm thử API (Postman + Newman)

### 3.1. Chuẩn bị và lệnh chạy

```powershell
# Database có đủ migration và dữ liệu demo
cd e-commerce\apps\backend
.venv\Scripts\python scripts\migrate.py
.venv\Scripts\python scripts\demo_reset.py

# Backend đang chạy ở cổng 5000; /readyz phải trả "ready"
cd e-commerce
npx newman run docs/postman/E-Market.postman_collection.json -e docs/postman/local.postman_environment.json -r cli,junit --reporter-junit-export docs/test-reports/newman-junit.xml
```

### 3.2. Kết quả

| | Đã chạy | Lỗi |
| --- | --- | --- |
| iterations | 1 | 0 |
| requests | 55 | 0 |
| test-scripts | 110 | 0 |
| prerequest-scripts | 2 | 0 |
| assertions | 282 | 0 |

Thời gian chạy 7,4 s. Dữ liệu nhận về khoảng 53,2 kB. Thời gian phản hồi trung bình 64 ms (min 4 ms, max 376 ms).

Mọi request đều được kiểm tra có `X-Request-ID`, header bảo mật `nosniff` và thời gian phản hồi dưới 2 s.

### 3.3. Luồng nghiệp vụ chính (happy path)

Luồng mua hàng từ 2 shop, chạy trên database thật:

| Bước | Request | Kết quả |
| --- | --- | --- |
| 1 | `POST /auth/sessions`: buyer, seller, admin đăng nhập | 201, refresh token chỉ nằm trong cookie HttpOnly |
| 2 | `POST /cart/items` × 2: thêm sản phẩm của 2 shop | 200, giỏ chia theo 2 shop |
| 3 | `POST /checkouts` | 201, tạo 1 đơn cho mỗi shop, thanh toán giả lập thành công, tổng phân bổ bằng tổng tiền |
| 4 | Gửi lại `POST /checkouts` với cùng `Idempotency-Key` | 200, trả lại checkout cũ, không tạo đơn mới |
| 5 | `GET /cart`, `GET /orders` | Giỏ trống, lịch sử có đủ 2 đơn |
| 6 | `POST /orders/{id}/cancellation`: hủy đơn còn `paid` | 200, `cancelled`, hoàn tiền |
| 7 | Seller: `POST /orders/{id}/shipment`, rồi `/completion` | 200, `shipping`, rồi `completed` |
| 8 | `GET /shops/me/orders` (seller) | 200 |
| 9 | Seller: `GET`/`PUT /products/{id}/inventory` | 200, đặt lại tồn kho = 100 |
| 10 | Admin: tạo, đổi tên, xóa danh mục; xem danh sách người dùng | 201 → 200 → 204; 200 |

### 3.4. Negative case và phân quyền

| Ca kiểm thử | Kỳ vọng | Kết quả |
| --- | --- | --- |
| Sai mật khẩu | 401 `invalid-credentials` | ✅ |
| Gọi `/users/me` không gửi token | 401 problem+json | ✅ |
| Token bị sửa | 401 | ✅ |
| Đăng xuất, sau đó dùng lại token cũ | 204, rồi 401 `session-ended` | ✅ |
| Tự gán role admin khi đăng ký (mass assignment) | 422 `validation-error` | ✅ |
| Tham số sai `limit=0` | 422, có `errors[].field` | ✅ |
| Sản phẩm không tồn tại | 404 problem+json | ✅ |
| Giá đã thay đổi khi checkout | 409 `price-changed`, trả giá mới | ✅ |
| Người mua khác xem lượt mua | 403 | ✅ |
| Người mua khác đọc đơn (BOLA) | 403 problem+json | ✅ |
| Hủy đơn đã giao cho vận chuyển | 409 `invalid-order-transition` | ✅ |
| Buyer gọi API của seller | 403 | ✅ |
| Seller sửa tồn kho của shop khác | 403 | ✅ |
| Tồn kho âm | 422 `validation-error` | ✅ |
| Buyer tạo danh mục | 403 | ✅ |
| Chuỗi SQL trong ô tìm kiếm | 200, chỉ được xử lý như văn bản | ✅ |

## 4. Bằng chứng

- Ảnh kết quả pytest: `191 passed` — *[chèn ảnh]*
- Ảnh bảng tổng kết Newman: 282 assertion, 0 failed — *[chèn ảnh]*
- Báo cáo JUnit: `docs/test-reports/newman-junit.xml`