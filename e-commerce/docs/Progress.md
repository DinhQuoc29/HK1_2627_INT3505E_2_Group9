# Tiến trình thực hiện

Cập nhật: 29/11/2026 · Nhánh: `feature/mvp-completion` (tách từ `main` tại `a2ad827`, đã gộp `feature/popular_`).

## 1. Trạng thái yêu cầu

### V1 (MVP)

| REQ | Nội dung | Trạng thái | Code / bằng chứng |
| --- | --- | --- | --- |
| REQ-01 | Đăng ký, đăng nhập email/mật khẩu, Google, Facebook | Xong | `accounts/`, `test_auth_api.py` |
| REQ-02 | Đăng xuất thu hồi phiên ngay | Xong | `test_logged_out_token_stops_working_immediately` |
| REQ-03 | Phân quyền theo vai trò và chủ sở hữu | Xong | `test_security.py` (BOLA/BFLA) |
| REQ-04 | Admin quản lý cây danh mục | **Xong (mới)** | `/admin/categories`, `catalog/admin_categories.py`, trang `/admin/categories` |
| REQ-05 | Seller đăng/sửa/ngừng bán sản phẩm, tồn kho | Xong (+ API tồn kho riêng) | `/shops/me/products`, `/products/{id}/inventory` |
| REQ-06 | Tìm kiếm, lọc giá/thương hiệu/tỉnh, xếp hạng theo luật | Xong (sửa xếp hạng cụm từ, tối ưu hiệu năng) | `discovery/search/rule_ranker.py`, migration 007; ML ranker đánh giá offline ở `ai/search-ranking` |
| REQ-07 | Chi tiết sản phẩm, chặn mua hàng đã ngừng bán | Xong | `/api/v2/products/{id}`, `checkout.py` |
| REQ-08 | Gợi ý trang chủ, sản phẩm tương tự, Phổ biến làm fallback | **Xong (mới)** | `discovery/recommendations/`, `discovery/popular/` |
| REQ-09 | Ngân sách mỗi sản phẩm, bộ lọc eligibility chung | **Xong (mới)** | `eligibility.py`, `test_budget_cap_applies_on_model_and_fallback_paths` |
| REQ-10 | Thông báo thu thập, tắt cá nhân hóa | **Xong (mới)** | `POST /events`, `discovery/activity/`, tracker frontend |
| REQ-11..14 | Giỏ nhiều shop, checkout kiểm giá/tồn kho, tách đơn theo shop, thanh toán giả lập, idempotency | Xong | `cart/`, `orders/checkout.py`, `test_checkout_api.py` |
| REQ-15 | Dòng hàng giữ tên/giá lúc mua | Xong | `order_items.product_name/unit_price` |
| REQ-16 | Seller giao/hoàn tất đơn, buyer theo dõi | Xong | `/orders/{id}/shipment`, `/completion` |
| REQ-17 | Hủy đơn hoàn kho/hoàn tiền đúng một lần | Xong | `orders/cancellation.py` |

### V2 (làm thêm)

| REQ | Nội dung | Trạng thái |
| --- | --- | --- |
| REQ-19 | Đánh giá sau mua, một lần mỗi dòng hàng, sửa/gỡ | **Xong** (`reviews/`, form trong chi tiết đơn) |
| REQ-20 | Đọc đánh giá và điểm trung bình | **Xong** (phân trang, tính lại `rating_avg`) |
| REQ-21 | Admin ẩn/hiện đánh giá | **Xong** (API + nút "Ẩn đánh giá" cho admin) |
| REQ-18 | Trợ lý mua sắm dạng chat | Chưa làm (`chat/` còn trống) |
| REQ-22 | Kiểm duyệt sản phẩm bị báo cáo | Chưa làm |

## 2. Đối chiếu yêu cầu các mốc báo cáo

| Mốc | Yêu cầu | Bằng chứng |
| --- | --- | --- |
| T12 | Brief, resource model, ERD, kiến trúc, OpenAPI + Swagger | `reports/T12.md`, `docs/ERD.drawio`, `apps/backend/openapi.yaml`, `/api/v1/docs` |
| T13 | Backend + DB thật, migration/seed, CRUD, luồng end-to-end, xác thực/phân quyền, Postman | `scripts/migrate.py`, `scripts/demo_reset.py`, `docs/postman/` |
| T14 | MVP đủ, OpenAPI khớp code có ví dụ, unit/integration/API test, test report, môi trường tái hiện, README | 70 operation khớp code (`test_openapi_contract.py`), `docs/Test_Report.md`, Docker Compose, CI |
| T14 | API design pattern có lý do | Idempotency-Key cho checkout; chuyển trạng thái đơn bằng tài nguyên con; problem+json; cursor pagination; fallback (circuit-breaker đơn giản) cho gợi ý |
| T15 | Automated tests + coverage | 191 + 107 test, coverage 96%, Newman 282 assertion |
| T15 | Hiệu năng p50/p95, throughput, error rate, một vấn đề + cải tiến | `docs/Performance_Report.md` (p95 510 → 240 ms ở 200 người dùng) |
| T15 | Security review, truy cập chéo | `docs/Security_Review.md`, `test_security.py` |
| T15 | Versioning, v1 → v2, deprecation, release, monitoring | `docs/API_Lifecycle.md`, `/api/v2/products`, `/metrics`, `/readyz`, `.github/workflows/ci.yml` |
| T15 | API as a product, quickstart | `docs/API_Guide.md` |

## 3. Việc nhóm cần làm tiếp

- Review và merge nhánh `feature/mvp-completion` vào `main`; gắn tag `v1.2.0` khi CI xanh.
- Viết báo cáo tuần T13–T15 và slide (phân công, đóng góp cá nhân, bài học) dựa trên các tài liệu ở mục 2.
- Ghi đóng góp cá nhân từ `git shortlog` và PR; mỗi thành viên chuẩn bị trả lời về phần mình phụ trách.
- Tùy chọn: đưa model ML (nhánh `feature/ml-recommendation`, `Duong`) vào pipeline ghi `user_recommendations` —
  service gợi ý đã ưu tiên đọc bảng này khi có dữ liệu mới.

## 4. Quyết định thiết kế

- Thanh toán giả lập được ghi ngay trong `POST /checkouts`; operation `payment-attempts` dự kiến trong đặc tả cũ đã bỏ.
- Gỡ đánh giá chuyển `status = hidden` (giữ UNIQUE `order_item_id` nên không đánh giá lại được — SPEC-19).
- Danh mục 2 cấp; sản phẩm chỉ gắn cấp 2; danh mục có sản phẩm không thể lên cấp 1.
- Gợi ý đọc danh sách model tính sẵn trước, rồi model nội dung `content-v1`, cuối cùng là Phổ biến; mọi nhánh qua cùng
  bộ lọc eligibility và có timeout 300 ms.
