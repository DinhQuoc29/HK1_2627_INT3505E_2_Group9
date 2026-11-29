# Đánh giá bảo mật API

Đối chiếu E-Market API với OWASP API Security Top 10 (2023) theo bài B10. Mỗi biện pháp kèm vị trí trong code và test
tự động chứng minh. Bộ test bảo mật chính: [`tests/test_security.py`](../apps/backend/tests/test_security.py) và
[`tests/test_operations.py`](../apps/backend/tests/test_operations.py); Postman folder "09 Bảo mật và đăng xuất".

## 1. Xác thực (authentication)

| Biện pháp | Chi tiết | Bằng chứng |
| --- | --- | --- |
| Mật khẩu | bcrypt có salt; quy tắc ≥ 8 ký tự, có chữ và số (đăng ký/đổi/đặt lại) | `accounts/authentication.py`, `test_auth_api.py` |
| Access token | JWT HS256, 15 phút, claim `sid` trỏ tới phiên trong DB; secret ≥ 32 ký tự bắt buộc khi khởi động | `config.py`, `current_auth` |
| Thu hồi tức thì | Mỗi request kiểm tra phiên còn hiệu lực → đăng xuất/khóa tài khoản có hiệu lực ngay | `test_logged_out_token_stops_working_immediately` |
| Refresh token | Chuỗi ngẫu nhiên, DB chỉ lưu SHA-256, cookie `HttpOnly; SameSite=Lax; Path=/api/v1/auth`, xoay vòng mỗi lần dùng | `test_auth_api.py` |
| Chống dò mật khẩu | Sai 5 lần → khóa 15 phút (429 + `Retry-After`); 20 request đăng nhập/đăng ký mỗi phút mỗi IP | `test_auth_api.py` |
| Token giả mạo | Sửa payload, `alg=none`, ký bằng khóa khác, chuỗi rác → 401 | `test_forged_and_tampered_tokens_are_rejected` |
| Google/Facebook | Xác minh chữ ký/audience với nhà cung cấp; Facebook kiểm `debug_token` đúng app | `test_google_real_verification.py` |

## 2. Phân quyền (authorization)

| OWASP | Rủi ro | Biện pháp | Test |
| --- | --- | --- | --- |
| API1 BOLA | Đọc/sửa đơn, lượt mua, giỏ, sản phẩm, tồn kho của người khác | Mọi truy vấn lọc theo người dùng/shop lấy từ phiên, không từ tham số client | `test_buyer_cannot_read_or_cancel_another_buyers_purchase`, `test_seller_only_sees_and_ships_orders_of_own_shop`, `test_seller_cannot_edit_another_shops_listing_or_stock`, `test_carts_are_isolated`, `test_stock_is_scoped_to_the_owning_shop` |
| API3 BOPLA | Mass assignment (tự gán `role`), lộ trường nhạy cảm | Pydantic `extra="forbid"`; schema response riêng không chứa `password_hash`, token, email người khác (review chỉ có `author.full_name`) | `test_mass_assignment_of_role_is_rejected`, `test_sensitive_fields_never_leave_the_server` |
| API5 BFLA | Buyer gọi chức năng seller/admin | `require_role(...)` trên từng route; admin không tự đăng ký được | `test_role_boundaries_for_functions`, `test_only_admins_manage_categories`, `test_admin_endpoints_forbidden_for_buyer_and_seller` |
| API6 Luồng nghiệp vụ nhạy cảm | Đặt trùng đơn, bán quá tồn kho | `Idempotency-Key` + `UNIQUE(buyer_id, idempotency_key)`; khóa dòng `SELECT ... FOR UPDATE` theo thứ tự cố định | `test_checkout_api.py`, đánh giá đồng thời `test_concurrent_submissions_create_a_single_review` |

Một yêu cầu bị từ chối **không thay đổi dữ liệu** — các test đều đọc lại DB sau 403/404 để khẳng định.

## 3. Đầu vào, tài nguyên và cấu hình

| OWASP | Biện pháp | Bằng chứng |
| --- | --- | --- |
| Injection | Toàn bộ truy vấn qua SQLAlchemy có tham số; `LIKE` dùng `autoescape` | `test_sql_metacharacters_in_search_are_treated_as_text` (`' OR 1=1 --`, `DROP TABLE`, `UNION SELECT`) |
| Validation | Pydantic cho body/query; lỗi trả 422 có `errors[]`, JSON hỏng trả 400; kiểu sai không bao giờ thành 500 | `test_invalid_*`, `test_response_schemas.py` |
| API4 Tiêu thụ tài nguyên | Giới hạn chung 600 req/phút/người dùng (hoặc IP) kèm `X-RateLimit-*`; lô sự kiện ≤ 50, 120 lô/phút/IP; body ≤ 1 MB (413); `limit` tối đa 50–100; timeout 300 ms cho model gợi ý | `test_global_rate_limit_per_client_with_headers`, `test_oversized_body_is_rejected_before_parsing` |
| API8 Cấu hình sai | Header `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Content-Security-Policy: default-src 'none'`, `Referrer-Policy: no-referrer`, HSTS khi `COOKIE_SECURE=true`; CORS tắt mặc định, chỉ mở cho origin cấu hình; lỗi 500 không lộ stack trace | `test_security_headers_on_api_and_relaxed_csp_on_docs`, `test_cors_only_for_configured_origins` |
| API9 Quản lý tài sản | Mọi route có trong OpenAPI; endpoint deprecated có Sunset | `test_openapi_contract.py`, `test_versioning.py` |
| Bí mật | Không có `.env`/secret trong Git (đã kiểm `git log`); container chạy user không phải root | `.gitignore`, `apps/backend/Dockerfile` |

## 4. Dữ liệu cá nhân và logging

- Log JSON chỉ ghi method, **mẫu route** (`/api/v1/orders/{order_id}`), status, thời gian, `request_id` — không ghi id
  cụ thể, query string, body hay header `Authorization` (`test_access_log_is_json_without_query_or_ids`).
- Người dùng tắt cá nhân hóa: server không lưu sự kiện hành vi, không đọc lịch sử, không dùng danh sách tính sẵn
  (`test_opted_out_buyer_gets_popular_without_reading_history`, `test_events_are_stored_for_guests_and_dropped_after_opt_out`).
- `/metrics` chỉ mở cho mạng nội bộ hoặc khi có `METRICS_TOKEN`; nginx trả 404 cho `/metrics` từ ngoài.

## 5. Rủi ro còn lại và khuyến nghị

| Rủi ro | Mức | Khuyến nghị |
| --- | --- | --- |
| Rate limit lưu trong bộ nhớ từng tiến trình: nhiều worker/instance thì hạn mức thực tế nhân lên | Trung bình | Chuyển sang Redis (token bucket dùng chung) khi chạy nhiều instance |
| Không có WAF/TLS ở môi trường demo | Trung bình | Đặt sau reverse proxy có TLS; bật `COOKIE_SECURE=true` để có HSTS và cookie Secure |
| Tài khoản demo mật khẩu `123456` | Cao nếu lộ ra ngoài | Chỉ seed ở DB local (script từ chối host không phải local); không chạy `seed_demo_accounts.py` ở production |
| Ảnh sản phẩm là URL ngoài | Thấp | Proxy/lưu ảnh nội bộ để tránh theo dõi người dùng qua bên thứ ba |
| Chưa có audit log riêng cho thao tác admin | Thấp | Đã log `admin_*` dạng JSON; nên đưa vào kho log tập trung có thời hạn lưu |
| Phụ thuộc bên thứ ba có lỗ hổng | Thấp | Thêm `pip-audit` và `npm audit` vào CI |
