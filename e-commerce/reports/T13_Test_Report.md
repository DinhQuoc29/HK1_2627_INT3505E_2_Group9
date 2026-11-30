# Báo cáo kiểm thử – Tuần 13

**Nhóm 9 · E-Market API**

| Mục | Giá trị |
| --- | --- |
| Ngày chạy | 30/11/2026 |
| Môi trường | Windows, Python venv, PostgreSQL 16 (Docker), backend FastAPI chạy tại `http://localhost:5000` |
| Công cụ | pytest + FastAPI TestClient (backend), Postman collection + Newman (API end-to-end) |

## 1. Tổng hợp

| Bộ kiểm thử | Phạm vi | Kết quả | Trạng thái |
| --- | --- | --- | --- |
| pytest (backend) | Unit + integration trên PostgreSQL thật | **191 passed**, 0 failed, 22 warnings, 107 s | ✅ Đạt |
| Newman (Postman) | 55 request, 9 thư mục nghiệp vụ | 55/55 request chạy được; **226/281 assertion đạt**, 55 không đạt | ⚠️ Cần chạy lại sau khi dựng dữ liệu demo (xem mục 3.3) |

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

### 3.1. Lệnh chạy

```powershell
cd e-commerce
npx newman run docs/postman/E-Market.postman_collection.json -e docs/postman/local.postman_environment.json
```

### 3.2. Kết quả lần chạy ngày 30/11/2026

| | Đã chạy | Lỗi |
| --- | --- | --- |
| iterations | 1 | 0 |
| requests | 55 | 0 |
| test-scripts | 110 | 3 |
| prerequest-scripts | 2 | 0 |
| assertions | 281 | 55 |

Thời gian chạy 6 s. Thời gian phản hồi trung bình 43 ms (min 2 ms, max 336 ms).

**Các ca đã đạt** (không phụ thuộc dữ liệu demo):

| Ca kiểm thử | Kỳ vọng | Kết quả |
| --- | --- | --- |
| Đăng ký người mua mới | 201, vai trò `buyer` | ✅ |
| Sai mật khẩu | 401 `invalid-credentials` | ✅ |
| Gọi `/users/me` không gửi token | 401 problem+json | ✅ |
| Tự gán role admin khi đăng ký (mass assignment) | 422 `validation-error` | ✅ |
| Tham số sai `limit=0` | 422, có `errors[].field` | ✅ |
| Sản phẩm không tồn tại | 404 problem+json | ✅ |
| Buyer gọi API của seller `/shops/me/orders` | 403 | ✅ |
| Buyer tạo danh mục | 403 | ✅ |
| Token bị sửa | 401 | ✅ |
| Chuỗi SQL trong ô tìm kiếm | 200, chỉ được xử lý như văn bản | ✅ |
| Đăng xuất, sau đó dùng lại token cũ | 204, rồi 401 `session-ended` | ✅ |

Mọi request đều trả `X-Request-ID`, header bảo mật `nosniff` và có thời gian phản hồi dưới 2 s.

### 3.3. Phân tích các assertion không đạt

55 assertion lỗi bắt nguồn từ **hai vấn đề môi trường**, không phải lỗi nghiệp vụ.

| # | Dấu hiệu | Nguyên nhân | Ảnh hưởng dây chuyền |
| --- | --- | --- | --- |
| 1 | `/readyz` trả 503 `not_ready` | Database chưa áp đủ migration. Volume Postgres tạo từ trước chỉ chạy các file SQL có sẵn lúc đó | Readiness lỗi (2 assertion) |
| 2 | Đăng nhập `admin@test.com` và `seller@test.com` trả 401; không tìm thấy sản phẩm "Test Shop" | Dữ liệu demo chưa được dựng: `demo_reset.py` chưa chạy, hoặc đã chạy trên một database khác | Thiếu token admin/seller, thiếu `productA` |

Do thiếu các biến `productA`, `orderA`, token admin và token seller, các request sau gọi tới URL rỗng (ví dụ `/products//inventory`, `/orders//shipment`) hoặc gửi body thiếu dữ liệu. Vì vậy các thư mục 04–08 nhận 400/401/404/422 thay vì kết quả mong đợi.

Phần logic tương ứng (checkout, xử lý đơn, phân quyền theo chủ sở hữu, tồn kho, danh mục) vẫn **đạt toàn bộ trong pytest** ở mục 2, trên database test được dựng đầy đủ.

### 3.4. Cách khắc phục và chạy lại

```powershell
cd e-commerce\apps\backend
.venv\Scripts\python scripts\migrate.py --status   # xem migration nào còn thiếu
.venv\Scripts\python scripts\migrate.py            # áp migration còn thiếu
.venv\Scripts\python scripts\demo_reset.py         # dựng tài khoản 3 vai trò + catalog demo
```

Sau đó khởi động lại backend, kiểm tra `http://localhost:5000/readyz` trả `ready`, rồi chạy lại Newman. Lưu kèm báo cáo JUnit làm bằng chứng:

```powershell
cd e-commerce
npx newman run docs/postman/E-Market.postman_collection.json -e docs/postman/local.postman_environment.json -r cli,junit --reporter-junit-export docs/test-reports/newman-junit.xml
```

> Sau khi chạy lại, cập nhật bảng ở mục 1 và 3.2 bằng kết quả mới.

## 4. Bằng chứng

- Ảnh kết quả pytest: `191 passed` — *[chèn ảnh]*
- Ảnh bảng tổng kết Newman — *[chèn ảnh]*
- Báo cáo JUnit: `docs/test-reports/newman-junit.xml` (sau khi chạy lại với `-r junit`)
