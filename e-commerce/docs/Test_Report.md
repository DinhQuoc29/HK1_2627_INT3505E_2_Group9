# Báo cáo kiểm thử

Chạy lại ngày 29/11/2026 trên nhánh `feature/mvp-completion`. Báo cáo JUnit gốc: `docs/test-reports/`
(`pytest-junit.xml`, `vitest-junit.xml`, `newman-junit.xml`). CI chạy toàn bộ ở `.github/workflows/ci.yml`.

## 1. Tổng hợp

| Tầng (theo B8) | Công cụ | Số ca | Kết quả |
| --- | --- | --- | --- |
| Unit + integration backend (DB thật) | pytest + FastAPI TestClient, PostgreSQL 16 | **191** | 191 đạt, 0 lỗi |
| Độ phủ backend | pytest-cov | 3.555 dòng lệnh | **96%** |
| Contract — đặc tả | openapi-spec-validator, Spectral (`.spectral.yaml`) | 70 operation | Hợp lệ, 0 lỗi lint |
| Contract — code ↔ spec | `test_openapi_contract.py` (route khớp 2 chiều, khóa trùng, header deprecated) | 6 | Đạt |
| Contract — response ↔ schema | `test_response_schemas.py` (jsonschema/OAS30 trên response thật) | 4 nhóm, 20+ response | Đạt |
| Frontend | Vitest + Testing Library, `tsc`, `vite build` | **107** | 107 đạt; typecheck và build sạch |
| End-to-end API | Postman + Newman (`docs/postman`) | 55 request, **282 assertion** | 0 lỗi (chạy trên dev và trên bản Docker) |
| Bảo mật | `test_security.py` (14 ca), `test_operations.py` (9 ca), Postman folder 09 (4 request) | 23 + 4 | Đạt — xem [Security_Review.md](Security_Review.md) |
| Hiệu năng | Locust 50 và 200 người dùng | 4 lượt × 90 s | 0 lỗi — xem [Performance_Report.md](Performance_Report.md) |

Test backend dùng database riêng `<tên DB>_test` (tự tạo và migrate trong `conftest.py`), không đụng dữ liệu demo.

## 2. Backend theo file

| File | Ca | Nội dung |
| --- | --- | --- |
| `test_auth_api.py` | 35 | Đăng ký, đăng nhập, khóa tài khoản, refresh xoay vòng, đăng xuất, Google/Facebook |
| `test_recommendations.py` | 16 | Gợi ý trang chủ (khách, mới, có lịch sử, đã mua, tắt cá nhân hóa, timeout Python + `statement_timeout` DB, lỗi model, ngân sách 100/101, danh sách tính sẵn), tương tự, sự kiện API, purchase phía server |
| `test_popular.py` | 15 | Công thức điểm Phổ biến, chống bot, đơn hủy, eligibility, giới hạn mỗi shop |
| `test_shops_api.py` | 14 | Shop và sản phẩm của seller |
| `test_roles_api.py` | 11 | Admin quản lý người dùng, khóa/mở, đổi mật khẩu |
| `test_email_flows.py` | 10 | Xác minh email, quên mật khẩu |
| `test_security.py` | 10 | BOLA, token giả mạo, đăng xuất, mass assignment, lộ dữ liệu, BFLA, SQL injection |
| `test_operations.py` | 9 | Request id, log JSON không lộ dữ liệu, header bảo mật, 413, rate limit theo user/IP, readiness, metrics, CORS |
| `test_admin_catalog_api.py` | 6 | Cây danh mục (đổi tên, chuyển, chống vòng/độ sâu, trùng tên, xóa), tồn kho theo chủ shop |
| `test_reviews_api.py` | 6 | Một đánh giá mỗi dòng hàng (kể cả 4 request đồng thời), sửa/gỡ, admin ẩn, điểm trung bình, phân trang |
| `test_openapi_contract.py` | 6 | Spec hợp lệ, code ↔ spec, problem+json, khóa trùng, header deprecated |
| `test_google_real_verification.py` | 6 | Xác minh ID token Google ký cục bộ |
| `test_entities.py`, `test_schema_sync.py` | 6 | Ràng buộc DB, model khớp migration |
| `test_versioning.py` | 4 | v1 có Deprecation/Sunset/Link, v2 cùng dữ liệu khác biểu diễn, metric gọi v1 |
| `test_response_schemas.py` | 4 | Response thật khớp schema (đọc công khai, có đăng nhập, lỗi, sự kiện, chi tiết v1/v2) |
| `test_checkout_api.py` | 2 (3 tham số) | Checkout idempotent, đổi giá, thanh toán lỗi, hủy hoàn kho/hoàn tiền một lần |
| `test_catalog_api.py` | 1 | Tìm kiếm và bộ lọc catalog |

Phần chưa phủ (4%): nhánh gửi email SMTP thật (`mailer.py` 63%), một số nhánh lỗi mạng của Google/Facebook.

## 3. Frontend theo nhóm

| Nhóm | Nội dung |
| --- | --- |
| Xác thực (`shared/auth/__tests__`) | Form đăng nhập/đăng ký, route guard theo vai trò, refresh token một lần, email, phiên |
| Người mua | Catalog v2, gợi ý trang chủ (khách/cá nhân hóa, ngân sách, danh sách rỗng), viết đánh giá |
| Người bán | Mở shop (nộp hồ sơ, chờ duyệt, từ chối), tổng quan shop, sản phẩm, đơn |
| Admin | Duyệt người bán, quản lý danh mục |
| Thu thập sự kiện | Gom lô, `X-Session-Id` ổn định, `keepalive`, gửi kèm token, lỗi mạng không ảnh hưởng trang |

## 4. Lỗi phát hiện và đã sửa trong đợt này

| # | Lỗi | Phát hiện bởi | Sửa |
| --- | --- | --- | --- |
| 1 | **Form mở shop không gửi được**: `ShopField` không `forwardRef` nên react-hook-form luôn đọc tên shop là `undefined` | Test frontend đang đỏ trên `main` (2 ca nộp hồ sơ) | `forwardRef` trong `SellerRegisterPage.tsx` |
| 2 | Tìm "tai nghe" trả sách "Tái Bản", "Nghệ thuật" lên đầu (khớp từng từ sau khi bỏ dấu) | Thử trên dữ liệu thật | Thêm bậc "tên chứa nguyên cụm từ" trong `rule_ranker.py` |
| 3 | Tìm kiếm tốn 47 ms CPU/truy vấn, p95 440 ms ở 200 người dùng | Locust + `EXPLAIN ANALYZE` | Migration 007: cột chuẩn hóa + chỉ mục trigram |
| 4 | Hai schema `Money` trùng tên trong `openapi.yaml`, PyYAML âm thầm ghi đè | `test_response_schemas.py` | Đổi tên `MoneyAmount`; thêm test chặn khóa trùng |
| 5 | Vi phạm quy tắc cấp body (vd. PATCH rỗng) bị trả 400 "JSON hỏng" thay vì 422 | Test API danh mục | Phân biệt "không phải object" với lỗi dữ liệu trong `common/errors.py` |
| 6 | Lượt xem sản phẩm ghi `dwell_ms = 0` (StrictMode/tải lại trang) | Kiểm tra DB khi dùng thật trên trình duyệt | Ghi khi rời trang và `pagehide`, bỏ lượt < 300 ms |
| 7 | Test chạy chung DB với dữ liệu demo | Rà soát | DB test riêng, tự migrate |
| 8 | `/healthz`, `/readyz` không đi qua nginx ở bản Docker | Newman chạy trên cổng 8080 | Thêm location proxy trong `nginx.conf` |

## 5. Chạy lại

```bash
cd e-commerce/apps/backend && .venv/bin/python -m pytest -q --cov=src tests        # cần Postgres đang chạy
cd e-commerce/apps/web && npm test && npm run typecheck && npm run build
cd e-commerce && npx newman run docs/postman/E-Market.postman_collection.json -e docs/postman/local.postman_environment.json
cd e-commerce && npx @stoplight/spectral-cli lint apps/backend/openapi.yaml --ruleset .spectral.yaml
```
