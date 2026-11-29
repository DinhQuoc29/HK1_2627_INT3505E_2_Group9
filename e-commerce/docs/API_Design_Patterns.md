# Các API design pattern đã áp dụng

Theo yêu cầu T14 ("phân tích ít nhất một API design pattern có lý do kỹ thuật"). Tham chiếu: JJ Geewax, *API Design
Patterns*; RFC 9457; RFC 8594/9745.

## 1. Request idempotency — `Idempotency-Key` cho checkout

**Vấn đề.** `POST /checkouts` trừ kho, tạo đơn và ghi thanh toán. Mạng chập chờn khiến client không biết request đã
thành công hay chưa; gửi lại một `POST` bình thường sẽ đặt hàng hai lần.

**Cách làm.** Client sinh khóa (UUID) cho mỗi lần xác nhận và gửi trong header `Idempotency-Key`. Server lưu
`(buyer_id, idempotency_key, request_hash)` với ràng buộc `UNIQUE` trong cùng transaction tạo đơn:

| Tình huống | Phản hồi |
| --- | --- |
| Khóa mới | `201 Created` + `Location`, tạo đơn |
| Cùng khóa, cùng nội dung (gửi lại) | `200 OK`, trả đúng kết quả cũ, không trừ kho lần hai |
| Cùng khóa, nội dung khác | `409 idempotency-key-conflict` |
| Mất kết quả hoàn toàn | `GET /checkouts?confirmation_key=...` để khôi phục |

**Đánh đổi.** Thêm một cột và một chỉ mục; client phải giữ khóa tới khi nhận phản hồi. Đổi lại an toàn khi thử lại, đúng
yêu cầu REQ-14. Bằng chứng: `test_checkout_retry_and_cancellation_apply_stock_and_refund_once`, Postman bước
"Gửi lại cùng Idempotency-Key".

## 2. Custom method dạng tài nguyên con cho chuyển trạng thái

**Vấn đề.** Đơn hàng có máy trạng thái (`paid → shipping → completed`, hoặc `cancelled`). `PATCH /orders/{id}
{"status": "cancelled"}` cho phép client đặt trạng thái tùy ý và che mất tác dụng phụ (hoàn kho, hoàn tiền).

**Cách làm.** Mỗi chuyển trạng thái là một tài nguyên con: `POST /orders/{id}/cancellation`, `/shipment`,
`/completion`. Mỗi endpoint kiểm tra quyền riêng (buyer hủy, seller giao) và trạng thái nguồn; chuyển sai trả
`409 invalid-order-transition` mà không chạy tác dụng phụ. Hủy lặp lại không hoàn tiền hai lần.

## 3. Problem Details (RFC 9457) cho mọi lỗi

Mọi lỗi có cùng cấu trúc `{type, title, status, detail, instance}`, lỗi dữ liệu thêm `errors[{field, message}]`, lỗi
nghiệp vụ thêm trường mở rộng (`changes`, `products`). Client phân nhánh theo `type` ổn định thay vì đọc câu chữ.
`test_openapi_contract.py` kiểm tra mọi response 4xx/5xx trong đặc tả đều là `application/problem+json`.

## 4. Fallback có giới hạn thời gian cho gợi ý (graceful degradation)

**Vấn đề.** Gợi ý cá nhân hóa phụ thuộc lịch sử và model; nếu chậm hay lỗi, trang chủ không được trống.

**Cách làm.** `discovery/recommendations/service.py` chạy model trong savepoint với `statement_timeout` của Postgres
(mặc định 300 ms). Quá giờ hoặc lỗi → trả danh sách Phổ biến tính sẵn, ghi rõ `source = popular` và
`fallback_reason` (`timeout`, `model_error`, `cold_start`, `guest`, `personalization_off`). Mọi nhánh đi qua cùng một
bộ lọc eligibility trước khi trả. Metric `recommendations_total{fallback_reason}` cho phép cảnh báo khi tỷ lệ fallback
tăng. Bằng chứng: `test_timeout_and_model_error_fall_back_to_eligible_popular`,
`test_database_statement_timeout_is_enforced`.

## 5. Phân trang và phiên bản

- Cursor pagination (`next_cursor` mã hóa `(created_at, id)`) cho danh sách thay đổi liên tục (đơn, đánh giá): ổn định
  khi có bản ghi mới chen vào, không phải `OFFSET` lớn.
- URI versioning + header `Deprecation`/`Sunset`/`Link` — xem [API_Lifecycle.md](API_Lifecycle.md).
