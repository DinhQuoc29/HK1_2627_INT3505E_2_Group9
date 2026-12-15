# Kế hoạch hoàn thiện luồng mua bán hàng thật

**Dự án:** E-Market · **Mục đích:** kế hoạch triển khai cho bài tập lớn · **Trạng thái:** MB-01–MB-08 đã triển khai; mã nguồn MB-09 đã có, chờ tài khoản VNPay sandbox để kiểm thử trực tiếp

## 1. Hiện trạng và đích đến

E-Market đã có luồng demo: seller đăng sản phẩm; buyer thêm giỏ, checkout nhiều shop; hệ thống trừ tồn kho và tạo một đơn cho mỗi shop; seller đánh dấu gửi/giao; buyer đánh giá sau khi giao. Checkout có khóa chống tạo đơn trùng, kiểm tra lại giá và tồn kho, còn hủy đơn trước khi gửi thì hoàn kho. Các bước này đã có API và test. Xem [project brief](01-Project-Brief.md), [checkout](../../backend/commerce/orders/service.py), [seller center](../../backend/commerce/sellers/service.py) và [test report](05-Test-Report.md).

Sau khi gửi hàng, seller ghi nhận tiền COD đã thu cho từng đơn shop. Buyer chỉ có thể xác nhận nhận hàng sau bước này. Khi chưa nhận được hàng, buyer có thể báo sự cố để admin xử lý, kể cả khi seller chưa ghi nhận thu tiền.

**Đích tối thiểu của bài tập lớn:** một buyer đặt được đơn **COD** với địa chỉ nhận hàng thật; seller thấy thông tin cần thiết để giao và cập nhật trạng thái; buyer theo dõi, xác nhận đã nhận hoặc báo sự cố; hệ thống ghi riêng trạng thái giao hàng và trạng thái thu tiền. Đây là luồng vận hành thủ công có thể minh họa một giao dịch thật, **không đồng nghĩa hệ thống đã tích hợp ngân hàng hoặc hãng vận chuyển**. Tích hợp cổng thanh toán chỉ trình diễn bằng sandbox nếu nhóm còn thời gian.

## 2. Quyết định nghiệp vụ cần chốt trước khi viết mã

1. **Phương thức thanh toán ưu tiên: COD theo từng đơn shop.** Một checkout vẫn tách thành nhiều đơn shop; mỗi shop có số tiền cần thu riêng. Không hiển thị `paid` khi buyer vừa đặt COD. Giữ dữ liệu thanh toán giả lập cũ để đọc lịch sử, nhưng không dùng nó cho đơn COD mới.
2. **Tách hai trục trạng thái.** Trạng thái đơn COD giai đoạn P0: `placed → confirmed → shipping → delivered`, hoặc `cancelled` trước khi gửi. Trạng thái tiền COD: `pending_collection → collected`, hoặc `voided` nếu hủy trước khi thu. `return_requested`, `returned` và hoàn tiền là công việc P1; cần migration và API bổ sung khi triển khai.
3. **Ai được xác nhận điều gì.** Seller xác nhận đơn rồi bấm **Mark as dispatched** khi gửi hàng. Sau khi buyer thanh toán, seller bấm **Record COD collected**, hệ thống tự tạo mã tham chiếu. Khi đó buyer mới có thể bấm **Confirm receipt**. Sau khi nhận hàng, buyer có thể đánh giá sản phẩm. Nếu buyer không xác nhận hoặc phản ánh không nhận hàng, admin giải quyết; seller không được đơn phương kết thúc tranh chấp.
4. **Tiền và phí.** Chốt cách tính phí giao hàng theo từng shop trước khi checkout; lưu ảnh chụp giá sản phẩm, phí giao và tổng phải thu tại lúc đặt. Với bài tập lớn, có thể dùng phí cố định do admin cấu hình theo shop; chưa cần tính phí qua API vận chuyển. Không tự ý đổi tổng sau khi buyer đã xác nhận.
5. **Chính sách đổi trả.** Buyer có thể yêu cầu trả trong 7 ngày sau khi xác nhận nhận hàng, chỉ khi hàng lỗi, sai hàng hoặc khác mô tả. Seller chịu phí gửi trả khi yêu cầu được chấp nhận. Với COD đã thu, lưu khoản cần hoàn và bằng chứng hoàn thủ công; chỉ ghi `refunded` sau khi xác nhận tiền đã được trả. Với COD chưa thu, không tạo giao dịch hoàn tiền giả.
6. **Giới hạn bản đầu.** Chưa làm ví điện tử, chia tiền thật cho nhiều shop, khuyến mãi, chat hay tích hợp hãng vận chuyển. Các hạng mục này không chặn luồng COD tối thiểu.

### Kết quả MB-01 và hợp đồng để triển khai tiếp

Hai quyết định nghiệp vụ đã chốt: **phí giao cố định theo shop do admin cấu hình** và **buyer xác nhận nhận hàng, admin xử lý tranh chấp**. Migration [`012_cod_order_foundation.sql`](../../database/migrations/012_cod_order_foundation.sql) và ORM đã tạo nền dữ liệu sau:

| Dữ liệu | Hợp đồng |
| --- | --- |
| `shops.cod_shipping_fee_vnd` | Phí COD cấu hình theo shop qua API/UI admin, mặc định `0` cho dữ liệu hiện tại. |
| `checkouts.payment_method` | Từ migration `016`, đơn mới chỉ nhận `cod` hoặc `vnpay`. Giá trị `simulated` chỉ còn trong lịch sử. Schema yêu cầu snapshot người nhận, điện thoại, địa chỉ, phường/xã, quận/huyện và tỉnh/thành với COD. |
| `shop_orders.status` | Đơn cũ giữ `paid`, `shipping`, `completed`, `cancelled`. Đơn COD mới bắt đầu tại `placed`; các bước tiếp theo là `confirmed`, `shipping`, `delivered` hoặc `cancelled` trước khi gửi. `shipping` dùng chung nhưng phân biệt bằng `payment_method` của checkout. |
| `shop_orders` | Lưu thời điểm seller xác nhận và thời điểm gửi đơn COD. Đơn cũ vẫn giữ thông tin vận đơn đã nhập. |
| `cod_order_payments` | Một bản ghi theo **đơn shop**: tổng hàng, phí giao snapshot, tổng phải thu sinh từ hai khoản đó; trạng thái `pending_collection`, `collected` hoặc `voided`. `collected` phải có thời điểm, người ghi và tham chiếu chứng từ. Đơn demo cũ tiếp tục dùng `payments`/`payment_allocations`. |

**Chuyển trạng thái ở P0:** buyer có thể hủy `placed/confirmed → cancelled`, hoàn kho và chuyển khoản COD `pending_collection → voided`. Seller đúng shop xác nhận `placed → confirmed` và gửi `confirmed → shipping` bằng nút **Mark as dispatched**. Seller ghi nhận khoản COD `pending_collection → collected`; hệ thống tự tạo mã tham chiếu. Đơn vẫn ở `shipping`. Sau đó buyer chủ đơn mới được xác nhận `shipping → delivered` nếu không có tranh chấp giao hàng đang mở. Gọi lại cùng thao tác trả trạng thái hiện tại và không ghi thêm audit. Admin giải quyết trường hợp tranh chấp thuộc MB-06. Không đánh dấu `collected` chỉ vì đơn đã `delivered`.

**Hợp đồng API hiện có:** `POST /api/v1/checkouts` nhận `delivery`, `payment_method: "cod"` và báo giá phí giao theo shop trong `shipping_fees`. COD yêu cầu địa chỉ, tạo receipt riêng có `payment_method: "cod"`, snapshot địa chỉ và mỗi đơn shop có `items_subtotal_vnd`, `shipping_fee_vnd`, `amount_due_vnd`, `collection_status`; **không có `payment.paid_at`**. `GET /api/v1/checkouts/{id}` trả cùng biến thể receipt để retry. Dùng cùng `confirmation_key` với địa chỉ hoặc phương thức thanh toán khác trả `409`; retry sau khi phí shop thay đổi vẫn trả receipt gốc. Nếu thiếu `payment_method` hoặc gửi `simulated`, API trả `422`. Seller dùng `POST /api/v1/shops/{shop_id}/orders/{order_id}/confirm` để xác nhận COD và `POST .../dispatch` không cần body để gửi hàng. Seller dùng `POST /api/v1/shops/{shop_id}/orders/{order_id}/record-collection` không cần body để ghi nhận đã thu COD. Hệ thống tự tạo mã tham chiếu theo số đơn, gọi lại vẫn trả kết quả cũ. Buyer dùng `POST /api/v1/orders/{order_id}/confirm-receipt` để xác nhận nhận hàng. Nếu seller chưa ghi nhận thu tiền, API trả `409 order_not_receivable` và giữ nguyên trạng thái đơn.

**Triển khai migration:** chạy `012` một lần sau `011` trên DB có sẵn; cơ chế khởi tạo DB mới của Compose đã mount tệp này. Không chạy lại migration trên DB đã áp dụng. Test hiện có dựng schema sạch; test mới còn dựng schema cũ, tạo đơn thanh toán giả lập rồi nâng lên `016` để kiểm tra dữ liệu vẫn đọc được.

## 3. Danh sách công việc theo thứ tự triển khai

`P0` là phạm vi phải xong để demo một đơn COD trọn vẹn. `P1` hoàn thiện xử lý sự cố và độ tin cậy. `P2` là mở rộng có thể trình bày bằng sandbox.

| ID | Ưu tiên | Công việc và đầu ra | Điều kiện nghiệm thu |
| --- | --- | --- | --- |
| MB-01 | P0 · nền tảng đã xong | Chốt state machine, hợp đồng API và migration `012_cod_order_foundation.sql`: địa chỉ giao hàng dạng snapshot, phí/tổng từng shop, trạng thái giao hàng và thu tiền, thời điểm gửi hàng. | Migration chạy trên DB mới và DB đã có đơn demo; đơn cũ vẫn đọc được. Kiểm tra `409` khi chuyển sai sẽ thuộc MB-03–MB-05, lúc có API chuyển trạng thái. |
| MB-02 | P0 · đã xong | Form checkout lấy họ tên, số điện thoại, địa chỉ, tỉnh/thành và ghi chú; backend kiểm tra dữ liệu, lưu snapshot trên checkout dùng chung cho các đơn shop, hiển thị lại trước nút xác nhận và trên receipt. | Đơn của hai shop dùng cùng địa chỉ đã xác nhận; sửa tên hồ sơ buyer sau đó không làm đổi địa chỉ trên receipt; dữ liệu sai bị từ chối. API cũ không gửi `delivery` vẫn hoạt động. |
| MB-03 | P0 · đã xong | Admin cấu hình phí giao cố định theo shop. Checkout COD báo tổng hàng + phí giao theo shop, tạo đơn `placed`, khoản phải thu `pending_collection`; giữ `confirmation_key`, kiểm tra lại giá/tồn kho và trừ kho đúng một lần. | Retry cùng khóa trả đơn gốc; hai buyer tranh sản phẩm cuối chỉ một người đặt thành công; màn hình không gọi COD là “đã thanh toán”. |
| MB-04 | P0 · đã xong | Seller xem địa chỉ giao hàng của **đúng shop mình quản lý**, xác nhận đơn rồi bấm **Mark as dispatched**. | Buyer/seller shop khác không đọc được địa chỉ; không gửi đơn đã hủy; gọi lại thao tác gửi giữ nguyên thời điểm gửi và không tạo thêm sự kiện. |
| MB-05 | P0 · đã xong | Buyer xem tiến trình đơn, địa chỉ, tiền phải trả và thời điểm gửi hàng. Seller ghi nhận thu COD trước khi buyer xác nhận nhận hàng. | Chỉ buyer sở hữu đơn xác nhận nhận; chỉ seller đúng shop ghi nhận thu tiền; trạng thái giao và tiền hiển thị độc lập, có lịch sử/audit. |
| MB-06 | P1 · đã xong | Chính sách hủy và sự cố: hủy trước khi gửi, hoàn kho đúng một lần; sau khi gửi tạo yêu cầu hỗ trợ/không nhận được hàng; sau khi giao có yêu cầu trả hàng với lý do và quyết định của seller/admin. Ghi khoản cần hoàn và bằng chứng hoàn COD nếu đã thu. | Không hoàn kho hai lần; đơn đang tranh chấp không bị tự động đóng; mọi quyết định có người thực hiện, thời điểm và lý do; không đánh dấu `refunded` trước khi hoàn thực tế. |
| MB-07 | P1 · đã xong | Thông báo trong ứng dụng cho đơn mới, đã gửi, đã nhận, yêu cầu trả hàng; số lượng chưa đọc hoặc danh sách sự kiện. Email có thể để sau. | Seller thấy đơn mới mà không phải đoán trạng thái; buyer thấy thay đổi trạng thái; xử lý sự kiện lặp không tạo thông báo trùng. |
| MB-08 | P1 · đã xong | Test tích hợp và test giao diện: các tình huống tại mục 5; cập nhật Postman, OpenAPI, README/runbook. | Backend test, frontend build và một test Playwright từ browser buyer → seller → buyer đều pass trên DB test riêng. |
| MB-09 | P2 · mã nguồn đã xong, chờ kiểm thử với VNPay | Cổng thanh toán **sandbox** cho trả trước một checkout nhiều shop: payment intent, callback/webhook đã xác minh, idempotency, hết hạn/thất bại, đối soát và refund sandbox. | Không đánh dấu `paid` trước callback hợp lệ; callback gửi lặp không tạo thêm đơn/trừ kho; thanh toán thất bại hoặc quá hạn giải phóng phần giữ kho theo chính sách. Không gọi sandbox là thu tiền thật. |

**Thứ tự phụ thuộc:** MB-01 → MB-02 → MB-03 → MB-04/MB-05 → MB-06/MB-07 → MB-08. MB-09 tách sau khi luồng COD ổn định. Nếu thời gian hạn chế, ưu tiên hoàn thành và kiểm thử toàn bộ P0 trước khi nhận P1/P2.

## 4. Kết quả triển khai MB-06–MB-08

- Migration `013_order_cases.sql` và `014_user_notifications.sql` lưu sự cố, quyết định, hoàn kho, hoàn COD thủ công và thông báo riêng từng người dùng có khóa chống trùng.
- Buyer, seller và admin xử lý case theo quyền. Trạng thái case độc lập với trạng thái đơn và khoản thu COD.
- Giao diện có luồng xử lý case cho cả ba vai trò và hộp thông báo với số chưa đọc.
- Backend test, frontend build và Playwright trên database test riêng kiểm tra luồng. Xem [runbook COD](12-COD-workflow-runbook.md) để chạy và hiểu giới hạn.

Checkout demo cũ tiếp tục dùng `payments` và `payment_allocations`. Checkout COD dùng `cod_order_payments`; chỉ ghi đã thu tiền sau khi seller bấm **Record COD collected**. Hệ thống tự tạo mã tham chiếu theo số đơn.

## 5. Kịch bản nghiệm thu bắt buộc

1. Admin có hai shop và hai seller; seller A không xem hoặc sửa đơn/địa chỉ của shop B.
2. Buyer thêm sản phẩm của cả hai shop, nhập địa chỉ, thấy giá hàng + phí giao từng shop, đặt COD một lần và nhận hai mã đơn.
3. Gửi lại cùng `confirmation_key` sau lỗi mạng: chỉ có một checkout, một lần trừ kho và hai đơn ban đầu. Giá/tồn kho đổi trong lúc xác nhận trả về lỗi để buyer xem lại.
4. Buyer hủy một đơn trước khi gửi: đúng shop đó hoàn kho, đơn shop còn lại vẫn tiếp tục. Seller không gửi được đơn đã hủy.
5. Seller bấm **Mark as dispatched**. Buyer thấy trạng thái **Shipped** và thời điểm gửi hàng. Kiểm tra nút **Confirm receipt** bị khóa. Seller bấm **Record COD collected** và hệ thống tự tạo mã tham chiếu. Nút mở khi trang cập nhật, buyer xác nhận đã nhận hàng. Lịch sử ghi đúng người và thời điểm; không có nhãn `paid` trước khi thu.
6. Buyer báo không nhận được hàng hoặc yêu cầu trả hàng; seller/admin xử lý theo quyền, lý do được lưu và không thể đóng tranh chấp bằng cách chỉ nhấn “đã giao”.
7. Test `401/403/404` cho truy cập chéo; test hai request đồng thời đặt đơn vị hàng cuối; test chuyển trạng thái lặp và chuyển sai; test trên browser với đúng Origin được cấu hình.

## 6. Tiêu chí hoàn thành và cách trình bày bài tập lớn

- **Hoàn thành P0** khi toàn bộ kịch bản 1–5 chạy trên giao diện với dữ liệu mới, test tự động tương ứng pass, và người xem phân biệt được “đã đặt”, “đang giao”, “đã nhận” với “đã thu tiền”.
- **Hoàn thành P1** khi kịch bản 6–7 pass, có test giao diện tự động và tài liệu giải thích cách xử lý sự cố. Không tuyên bố có hoàn tiền thực nếu chỉ ghi một bản ghi thủ công.
- **Demo đề xuất:** dùng buyer và hai seller demo; đặt COD hai shop, cho một đơn đi tới thu tiền rồi xác nhận nhận hàng, hủy đơn còn lại; chạy lại cùng khóa xác nhận để chứng minh không tạo đơn trùng; sau đó trình bày một yêu cầu trả hàng.
- **Bằng chứng nộp:** migration + sơ đồ trạng thái, OpenAPI cập nhật, test backend/browser, Postman collection, ảnh hoặc video màn hình, nhật ký demo và phần giới hạn còn lại trong báo cáo cuối kỳ.

Kế hoạch này mở rộng [phạm vi MVP hiện tại](01-Project-Brief.md). MB-01–MB-09 đã có trong mã nguồn. Xem [hướng dẫn VNPay sandbox](13-VNPAY-sandbox.md) để đăng ký khóa, cấu hình IPN HTTPS và hoàn tất kiểm thử trực tiếp.
