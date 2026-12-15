# VNPay sandbox: cấu hình và trình diễn MB-09

## 1. Phạm vi đã triển khai

Checkout `payment_method: "vnpay"` tạo một giao dịch cho toàn bộ giỏ hàng nhiều shop, gồm tiền hàng và phí giao của từng shop. API giữ tồn kho tối đa 30 phút, trả URL thanh toán có chữ ký, rồi chỉ chuyển các đơn sang `paid` khi nhận IPN hợp lệ. IPN lặp được xử lý một lần; thanh toán thất bại hoặc hết hạn hoàn kho. Thanh toán thành công sau khi hết hạn được ghi `late_paid` và tạo yêu cầu hoàn toàn bộ; không khôi phục đơn đã hủy. Buyer có thể hủy một đơn shop đã trả trước trước khi gửi hàng; hệ thống tạo yêu cầu hoàn đúng phần của shop đó. Admin gửi yêu cầu hoàn tiền sandbox và có API truy vấn giao dịch để đối soát nếu IPN thiếu. Đây là giao dịch **sandbox**, không thu tiền thật.

## 2. Cấu hình trên Windows với ngrok

Dùng PowerShell tại thư mục gốc dự án. Ví dụ này dùng API ở `127.0.0.1:8010` và giao diện ở `http://127.0.0.1:5173`. Bạn có thể demo trên cùng máy mà không cần thuê máy chủ.

### Tạo địa chỉ HTTPS

Nếu chưa có [ngrok cho Windows](https://ngrok.com/download/windows), tải và cấu hình authtoken theo hướng dẫn của ngrok. Nếu ngrok chưa có trong PATH, thay lệnh `ngrok` bằng `& 'đường dẫn đầy đủ tới ngrok.exe'`.

```powershell
ngrok config check
ngrok http http://127.0.0.1:8010 --traffic-policy-file .\docs\course\vnpay-ngrok.yml
```

Giữ cửa sổ mở. Sao chép địa chỉ HTTPS ở dòng `Forwarding` trước dấu `->`, bỏ dấu `/` cuối. Trong các bước dưới, thay `https://TEN-MIEN-NGROK` bằng địa chỉ đó. [Quy tắc ngrok](vnpay-ngrok.yml) chỉ chuyển tiếp GET tới hai đường dẫn VNPay. Trang gốc và `/docs` qua ngrok trả 404 theo thiết kế. Mở giao diện bằng địa chỉ cục bộ.

### Đăng ký và nhận khóa

1. Mở [Đăng ký Merchant môi trường test](https://sandbox.vnpayment.vn/devreg). Điền tên website E-Market, URL HTTPS ngrok, email của bạn, mật khẩu cho tài khoản sandbox và mã xác nhận. Làm theo email VNPay gửi về để lấy `vnp_TmnCode` và `vnp_HashSecret`.
2. Cung cấp cho VNPay **IPN URL** `https://TEN-MIEN-NGROK/api/v1/payments/vnpay/ipn` theo hướng dẫn trong email. Nếu chưa rõ cách cập nhật, liên hệ [hỗ trợ VNPay](https://sandbox.vnpayment.vn/apis/contact/) kèm TmnCode và IPN URL. Địa chỉ website khi đăng ký và URL nhận IPN là hai thông tin riêng.
3. Thêm hoặc sửa các dòng sau trong `.env` ở thư mục gốc. Thay hai giá trị trống bằng thông tin trong email. Không đưa khóa bí mật vào frontend, Git hoặc chat.

```dotenv
VNPAY_TMN_CODE=
VNPAY_HASH_SECRET=
VNPAY_RETURN_URL=https://TEN-MIEN-NGROK/api/v1/payments/vnpay/return
EMARKET_APP_ORIGIN=http://127.0.0.1:5173
```

Return URL xác minh chữ ký và cập nhật kết quả khi người mua quay lại trang đơn hàng. IPN là thông báo từ máy chủ VNPay, tiếp tục cập nhật kết quả khi người mua đóng trình duyệt hoặc gửi lại thông báo. Hai đường đều kiểm tra chữ ký, mã giao dịch và số tiền trước khi đổi trạng thái. Nếu địa chỉ ngrok đổi, cập nhật cả hai URL. Xem [tài liệu PAY](https://sandbox.vnpayment.vn/apis/docs/thanh-toan-pay/pay.html) và [truy vấn, hoàn tiền](https://sandbox.vnpayment.vn/apis/docs/truy-van-hoan-tien/querydr%26refund.html).

## 3. Khởi động và kiểm tra

Dùng dịch vụ và cơ sở dữ liệu đã chuẩn bị theo [README](../../README.md), bao gồm migration `015`. Sau khi sửa `.env`, dừng tiến trình API cũ rồi chạy lại để nạp cấu hình. Mỗi khối lệnh dùng một cửa sổ PowerShell.

```powershell
uv run --locked --env-file .env uvicorn backend.app.main:app --host 127.0.0.1 --port 8010 --no-access-log
```

Nếu frontend hoặc worker hết hạn chưa chạy, khởi động từng dịch vụ còn thiếu. Worker kiểm tra mỗi 30 giây để hoàn kho khi hết hạn giữ hàng.

```powershell
$env:EMARKET_API_PROXY_TARGET='http://127.0.0.1:8010'
npm.cmd --prefix frontend run dev
```

```powershell
uv run --locked --env-file .env python -m scripts.expire_vnpay_intents
```

Kiểm tra IPN bằng một yêu cầu không có chữ ký, không tạo đơn hàng.

```powershell
Invoke-RestMethod 'https://TEN-MIEN-NGROK/api/v1/payments/vnpay/ipn' -Headers @{'ngrok-skip-browser-warning'='1'}
```

| Kết quả | Ý nghĩa |
| --- | --- |
| `97 Invalid checksum` | Đã tới API và API nhận cấu hình. Đây là kết quả mong đợi khi gọi thử không có chữ ký. Chưa chứng minh khóa đúng hoặc VNPay đã đăng ký IPN. |
| `99 Gateway not configured` | Kiểm tra ba biến VNPay và khởi động lại API. |
| `404` | Kiểm tra đúng đường dẫn `/api/v1/payments/vnpay/ipn` và không có dấu `/` cuối. |
| Lỗi kết nối từ ngrok đến API | Kiểm tra `http://127.0.0.1:8010/api/v1/health/ready` và cổng trong lệnh ngrok. |

Khi thử thanh toán trên máy demo, dùng [thẻ NCB và OTP thử nghiệm của VNPay](https://sandbox.vnpayment.vn/apis/docs/gioi-thieu/). Nếu trang biên nhận vẫn hiện `pending`, kiểm tra địa chỉ IPN đã cung cấp cho VNPay và việc ngrok đang chạy trước khi đặt đơn mới.

Sau khi seller bấm **Mark as dispatched**, đơn VNPay chuyển sang `shipping`.
Buyer bấm **Confirm receipt** để chuyển sang `delivered` mà không cần ghi nhận
thu tiền COD. Buyer có thể báo chưa nhận hàng hoặc yêu cầu hoàn hàng trong 7 ngày
sau khi xác nhận nhận. Seller/admin xử lý hoàn hàng như COD. Khi xác nhận hàng trả
đã về shop, hệ thống hoàn kho và tạo yêu cầu hoàn tiền VNPay sandbox. Admin gửi yêu
cầu tại **VNPay refunds**. Chỉ kết quả sandbox hợp lệ mới đánh dấu case đã hoàn tiền.

## 4. Kịch bản trình diễn

1. Buyer thêm hàng của hai shop, nhập địa chỉ, chọn **VNPay sandbox** và đặt hàng. Receipt có `awaiting_payment`, URL chuyển sang VNPay và hạn thanh toán 30 phút. Lặp lại cùng `confirmation_key` trả receipt cũ.
2. Hoàn tất thanh toán trong sandbox. Sau IPN thành công, receipt và đơn của cả hai shop chuyển `paid`; seller mới được xử lý đơn. Làm mới trang hoặc callback lặp không tạo thêm thanh toán.
3. Buyer hủy một đơn chưa gửi. Admin mở `/admin/payments`, gửi yêu cầu hoàn sandbox tương ứng. Một shop được hoàn không ảnh hưởng đơn shop còn lại. Nếu callback hoàn trả không thể xác minh hoặc mạng ngắt, trạng thái `needs_review` yêu cầu kiểm tra trực tiếp trên VNPay trước khi thực hiện tiếp; không tự gửi lặp vì có nguy cơ hoàn hai lần.
4. Nếu thiếu IPN, admin gọi `POST /api/v1/admin/vnpay-intents/{checkout_id}/reconcile` với JWT admin và header `Origin` của frontend. API xác thực phản hồi truy vấn đã ký của VNPay rồi cập nhật intent. Nếu quá 30 phút, worker hoàn kho; một thanh toán đến muộn được đưa vào hàng hoàn tiền.

## 5. Giới hạn và kiểm thử

Backend có test tự động cho IPN hợp lệ/sai chữ ký/sai số tiền, callback lặp, đơn nhiều shop, hết hạn/hoàn kho, thanh toán đến muộn, truy vấn giao dịch và hoàn một shop. Chưa thể kiểm thử end-to-end với máy chủ VNPay thực tế khi chưa có `TmnCode`, `HashSecret` và IPN HTTPS công khai. Cần chạy kịch bản mục 4 sau khi nhận tài khoản sandbox. Refund `failed` hoặc `needs_review` cần admin kiểm tra giao dịch trên cổng VNPay; ứng dụng không tự xác nhận hoàn tiền khi phản hồi chưa rõ.
