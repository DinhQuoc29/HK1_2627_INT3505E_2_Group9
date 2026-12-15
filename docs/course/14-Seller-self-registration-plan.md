# Kế hoạch: người dùng đăng ký trở thành người bán

**Nhánh:** `feature/seller-self-registration`  
**Trạng thái:** Đã triển khai trên nhánh; cần áp dụng migration 017 cho database đang dùng.

## Hiện trạng

- `POST /api/v1/users` chỉ tạo tài khoản `buyer`.
- Admin tạo tài khoản `seller`, tạo shop và thêm người bán vào `shop_members` qua các API riêng.
- Seller Center chỉ mở cho tài khoản có `role = seller` và đã là thành viên shop.
- Nhiều API mua hàng chỉ cho `role = buyer`. Chuyển trực tiếp vai trò từ buyer sang seller sẽ làm tài khoản không dùng được giỏ hàng, đơn mua, đánh giá và một số chức năng tìm kiếm cá nhân hóa.
- Đăng nhập Google và liên kết Google hiện cũng chỉ hỗ trợ buyer.

## Luồng đề xuất

1. Người dùng đăng nhập tài khoản hiện có, mở **My account → Become a seller**.
2. Người dùng gửi tên shop, tỉnh/thành và thông tin liên hệ cơ bản. Hệ thống lưu đơn đăng ký ở trạng thái `pending`; chưa tạo shop hay cấp quyền bán.
3. Người dùng xem trạng thái đơn. Hệ thống ngăn gửi nhiều đơn `pending` cho cùng một tài khoản.
4. Admin xem danh sách, duyệt hoặc từ chối kèm lý do. Thao tác được ghi audit.
5. Khi duyệt, một giao dịch cơ sở dữ liệu tạo shop, thêm người đăng ký vào `shop_members`, cấp quyền seller và cập nhật đơn thành `approved`. Phí giao COD dùng giá trị mặc định hiện có; admin có thể chỉnh sau.
6. Người dùng tải lại phiên hoặc hồ sơ để thấy Seller Center; khi bị từ chối, họ thấy lý do và có thể gửi lại đơn đã chỉnh sửa.

Giai đoạn này dùng **admin duyệt trước khi kích hoạt** và **một tài khoản vừa mua vừa bán**.

## Công việc triển khai

| Bước | Công việc | Kết quả |
| --- | --- | --- |
| 1. Dữ liệu | Migration mới cho `seller_applications`: người gửi, thông tin shop, trạng thái, thời điểm, người duyệt, lý do từ chối và shop đã tạo. Ràng buộc chỉ một đơn `pending` mỗi người; khóa/transaction chống duyệt hai lần. | Lưu và truy vết được từng đơn đăng ký. |
| 2. Backend người dùng | API tạo và xem đơn của chính mình; kiểm tra dữ liệu, trạng thái, trùng đơn và xác thực. | Buyer có thể gửi và theo dõi đơn. |
| 3. Backend admin | API liệt kê, duyệt, từ chối; tạo shop và membership nguyên tử; audit và trạng thái hiển thị cho người dùng. | Admin xử lý được đơn mà không phải tạo seller/shop thủ công. |
| 4. Quyền tài khoản | Nếu một tài khoản được mua và bán, cho seller dùng các quyền buyer phù hợp; cập nhật cả Google sign-in/link và các điều kiện hiển thị frontend. Không cấp quyền admin qua luồng đăng ký. | Sau khi duyệt, người dùng vẫn xem được đơn mua cũ và có thể tiếp tục mua hàng. |
| 5. Giao diện | Biểu mẫu tại trang tài khoản, trạng thái `pending/approved/rejected`, lý do từ chối; hàng đợi duyệt trong Admin Console; điều hướng tới Seller Center sau duyệt. | Luồng demo hoàn chỉnh trên trình duyệt. |
| 6. Tài liệu và kiểm thử | OpenAPI, hướng dẫn demo; test quyền, trùng đơn, xung đột slug, duyệt lặp, từ chối rồi gửi lại, quyền mua sau khi thành seller; Playwright cho giao diện chính. | Có bằng chứng nghiệm thu cho bài tập lớn. |

## Giới hạn giai đoạn đầu

- Chỉ dùng thông tin shop cần cho mô hình dữ liệu hiện tại; chưa thu giấy tờ định danh, mã số thuế hoặc tài khoản ngân hàng.
- Shop được tạo sau khi duyệt, nên đơn bị từ chối không để lại shop trống.
- Chưa tự động chuyển tiền cho seller; VNPay hiện là sandbox.

## Tiêu chí nghiệm thu

1. Buyer tạo đơn và thấy `pending`; gửi lại khi đang chờ không tạo bản ghi thứ hai.
2. Admin duyệt một lần: có đúng một shop và một membership; người khác không thể duyệt.
3. Buyer được duyệt vào Seller Center, tạo sản phẩm và vẫn truy cập được các chức năng mua hàng.
4. Admin từ chối kèm lý do; người dùng thấy lý do và gửi lại được.
5. Đường dẫn API và UI trả `401/403` đúng quyền; xử lý hai yêu cầu duyệt đồng thời không tạo shop trùng.

## Chạy và demo

1. Áp dụng migration `database/migrations/017_seller_applications.sql` trên database hiện có. Nếu dùng Docker Compose với container cũ, tạo lại container PostgreSQL để mount migration mới nhưng giữ volume, rồi chạy file SQL theo hướng dẫn trong README.
2. Khởi động lại backend và frontend. Đăng nhập buyer, mở `/account`, chọn **Become a seller**, nhập tên shop, URL name (chữ thường, số, dấu gạch nối), mã tỉnh và số điện thoại, rồi gửi.
3. Đăng nhập admin, mở `/admin/applications`, chọn **Approve and create shop** hoặc nhập lý do và **Reject**.
4. Trở lại tài khoản buyer, mở `/seller/apply` và bấm **Refresh status**. Nếu được duyệt, vào `/seller` để tạo sản phẩm. Tài khoản này vẫn có thể truy cập giỏ hàng và đơn mua.

API: `POST /api/v1/seller-applications`, `GET /api/v1/seller-applications/me`,
`GET /api/v1/admin/seller-applications`, `POST /api/v1/admin/seller-applications/{id}/approve`,
`POST /api/v1/admin/seller-applications/{id}/reject`.
