# Popular: danh sách sản phẩm phổ biến

Tài liệu cho phần **Phổ biến** (POP-1, SPEC-08/09/10): cách tính điểm, API, cách chạy và kiểm thử.
Code: `apps/backend/src/discovery/popular/`. Không dùng ML, chỉ SQL và quy tắc.

## 1. Mục tiêu

| Yêu cầu | Đáp ứng |
| --- | --- |
| SPEC-08: danh sách phổ biến tính sẵn, đọc được khi không có model | Job tính `product_popularity` 15 phút/lần; API chỉ đọc bảng này |
| SPEC-09: một bộ lọc chung | Chỉ trả sản phẩm đang bán, còn hàng, giá ≤ `max_price` |
| SPEC-10: người tắt cá nhân hóa vẫn có gợi ý | Popular không đọc lịch sử cá nhân; log không gắn `user_id` của họ |
| Fallback cho gợi ý cá nhân | Module `discovery/recommendations` gọi `popular.ranked()` khi `guest`, `personalization_off`, `cold_start`, `timeout`, `model_error` |
| Độ trễ p95 ≤ 300 ms | Đo được khoảng 25 ms (gồm cả ghi log) |

## 2. Luồng dữ liệu

```
behavior_events (product_view, click, add_to_cart) ──┐
orders + order_items (paid / shipping / completed) ───┤
                                                      ▼
              JOB scoring.refresh()  (scripts/compute_popularity.py, 15 phút/lần)
                ├─ bước 1: product_daily_stats   (1 dòng / sản phẩm / ngày UTC)
                └─ bước 2: product_popularity    (1 điểm / sản phẩm, cửa sổ 30 ngày)
                                                      │
GET /api/v1/recommendations/popular | /new-user       ▼
   routes.py ──► service.py: lọc + sắp xếp + giới hạn shop ──► thẻ sản phẩm
                    └─► ghi recommendation_requests / recommendation_items
```

**Tính trước, đọc nhanh.** Phần nặng (gom hàng trăm nghìn event) chạy nền. Lúc đọc chỉ có một câu SQL trên bảng đã tính.

## 3. Công thức điểm (`scoring.py`)

### 3.1. Đếm theo ngày: `product_daily_stats`

| Cột | Cách đếm |
| --- | --- |
| `view_count`, `click_count`, `add_to_cart_count` | Số lần (thô), dùng cho báo cáo và CTR |
| `unique_viewers` | Số **người khác nhau** có `product_view` trong ngày |
| `unique_clickers` | Số **người khác nhau** có `click` trong ngày (migration 006) |
| `unique_cart_adders` | Số **người khác nhau** có `add_to_cart` trong ngày (migration 006) |
| `order_count`, `units_sold` | Số đơn hợp lệ / số món, theo ngày `paid_at` |

- "Người" = `user_id`, hoặc `session_id` nếu là khách.
- Đơn hợp lệ = `paid`, `shipping`, `completed`. Đơn `cancelled` không tính.
- Ngày tính theo UTC. Mỗi lần chạy tính lại cả 30 ngày, để đơn bị hủy sau đó được trừ ra.

### 3.2. Điểm 30 ngày: `product_popularity.score`

```
tương_tác_ngày = 1·unique_viewers + 0.5·unique_clickers + 3·unique_cart_adders + 10·order_count
score          = Σ(30 ngày) 0.5^(tuổi_ngày / 7) · tương_tác_ngày · (1 + 0.1·(R − 3))
R              = (5·m + Σsao) / (5 + n)
```

| Thành phần | Ý nghĩa |
| --- | --- |
| Trọng số 1 / 0.5 / 3 / 10 | Càng gần hành động mua càng nặng. Click thấp hơn view vì click thường đi kèm view |
| `0.5^(tuổi/7)` | Chu kỳ bán rã 7 ngày: 7 ngày trước còn 0.5, 14 ngày còn 0.25, 29 ngày còn ~0.06 |
| `R` (Bayes) | Thêm 5 "đánh giá ảo" ở mức trung bình toàn sàn `m` (chưa có đánh giá nào thì `m = 3`), nên sản phẩm ít đánh giá không nhảy vọt |
| `1 + 0.1·(R − 3)` | Dao động khoảng 0.8–1.2: đánh giá chỉ điều chỉnh, tương tác mới là chính |

Sản phẩm không có tương tác trong 30 ngày thì không có dòng trong `product_popularity` (coi như điểm 0).

### 3.3. Ví dụ (m = 4.5)

| Sản phẩm | Hoạt động | Score |
| --- | --- | --- |
| A: mới hot | Hôm nay và hôm qua, mỗi ngày 10 người xem, 4 người bấm, 1 người thêm giỏ, 1 đơn; chưa có đánh giá | (25 + 25·0.91)·1.15 ≈ **54.8** |
| B: hết hot | 25 ngày trước: 60 xem, 20 bấm, 5 thêm giỏ, 4 đơn; 100 đánh giá TB 4.8 | 125·0.084·1.18 ≈ **12.4** |
| C: bot | Hôm nay 1 phiên xem và bấm 300 lần | (1 + 0.5)·1.15 ≈ **1.7** (đếm click thô sẽ là ~174) |

### 3.4. Vì sao đếm "người khác nhau" (migration 006)

Công thức ban đầu dùng `0.5 · click_count` thô. Trên dữ liệu giả lập, một phiên bấm lặp 300 lần
đẩy sản phẩm lên **top 3**; sau khi đổi sang `unique_clickers` thì tụt xuống **ngoài hạng 800**.
Migration `006_popularity_unique_counts.sql` thêm 2 cột `unique_clickers`, `unique_cart_adders`
(cột thô giữ nguyên) và index `orders(paid_at)`.

### 3.5. An toàn khi chạy job

- Ghi đè bằng `DELETE + INSERT` trong **một transaction** (không `TRUNCATE`): người đọc vẫn thấy bản cũ trọn vẹn tới khi commit.
- `pg_advisory_xact_lock`: hai job chạy chồng nhau thì job sau đợi job trước.
- Job lỗi thì bảng giữ bản cũ; `compute_popularity.py --every` in lỗi rồi thử lại ở lượt sau.
- Thời gian chạy trên dữ liệu mẫu (~220 nghìn event, ~1.750 sản phẩm): khoảng 0.2–0.3 giây.

## 4. Đọc danh sách (`service.py`)

### 4.1. `ranked(s, n, max_price, category, exclude, shop_cap)`

Một câu SQL:

1. **Lọc**: `status = 'active'`, `inventories.quantity > 0`, `price ≤ max_price`, đúng danh mục (cấp 2, hoặc cấp 1 thì gồm cả con), không nằm trong `exclude`.
2. `LEFT JOIN product_popularity`: chưa có điểm thì tính `0`, nên danh sách không rỗng khi job chưa chạy.
3. `row_number() OVER (PARTITION BY shop_id ...)`: thứ hạng của món trong shop.
4. `ORDER BY (shop_rank > cap), score DESC, rating_count DESC, created_at DESC, id`: món vượt giới hạn shop xuống cuối, không bị bỏ.
5. `LIMIT n`.

Giới hạn shop mặc định: `ceil(limit / 5)`, tối thiểu 2 (20 món thì mỗi shop tối đa 4 món ở phần đầu).

Lọc lúc đọc chứ không lúc tính, vì tồn kho và giá đổi nhanh hơn chu kỳ 15 phút của job.

### 4.2. `new_user_mix(s, limit, max_price, seed)`

Cho người chưa có lịch sử:

1. Lấy tập lớn từ `ranked()` (khoảng 300–500 món), gom theo danh mục cấp 2.
2. Chọn ngẫu nhiên 10 danh mục, với `seed = "<user_id hoặc session_id>:<ngày UTC>"`: cùng người, cùng ngày thì cùng kết quả.
3. Lấy luân phiên món tốt nhất của từng danh mục, vẫn tôn trọng giới hạn shop.
4. Thiếu thì bù bằng danh sách phổ biến chung.

### 4.3. Hàm dùng chung (module khác đang gọi, **không đổi tên/tham số**)

| Hàm | Dùng bởi |
| --- | --- |
| `ranked()` | `discovery/recommendations` (fallback, bù danh sách) |
| `cards()` | Lấy thẻ hiển thị theo đúng thứ tự, cả 2 module |
| `log_request(..., fallback_reason, source, model_version)` | Ghi log, cả 2 module |
| `default_shop_cap()`, `computed_at()`, `MAX_LIMIT` | `discovery/recommendations` |
| `routes.MAX_PRICE`, `routes._session_id`, `schema.PopularProductOut` | `discovery/recommendations/routes.py` |

## 5. API

Cả hai: công khai (khách dùng được). Có `Authorization: Bearer` thì token phải hợp lệ (sai trả 401).
Header tùy chọn `X-Session-Id` (UUID do FE sinh; sai định dạng thì bỏ qua). Response có `Cache-Control: no-store`.

### 5.1. `GET /api/v1/recommendations/popular`

Tab / khối "Đang thịnh hành".

| Tham số | Kiểu | Mặc định | Ghi chú |
| --- | --- | --- | --- |
| `limit` | int 1–50 | 20 | |
| `max_price` | int ≥ 1 | không | Ngân sách mỗi món (VND) |
| `category` | slug | không | Cấp 1 hoặc cấp 2 |

### 5.2. `GET /api/v1/recommendations/new-user`

Người mới: trộn khoảng 10 danh mục. Tham số `limit`, `max_price`.

### 5.3. Response (cả hai)

```json
{
  "request_id": "3f2a…",
  "placement": "popular",
  "computed_at": "2026-11-28T16:45:00Z",
  "items": [
    {
      "id": "9c1e…", "name": "Nồi chiên không dầu …", "brand": "Lock&Lock",
      "price": 1290000, "in_stock": true, "image_url": "https://salt.tikicdn.com/…",
      "shop": { "id": "…", "name": "Tiki Trading", "province": { "code": "79", "name": "…" } },
      "score": 152.4317
    }
  ]
}
```

| Trường | Ý nghĩa |
| --- | --- |
| `request_id` | FE gửi kèm impression/click dưới dạng `rec_request_id` |
| `placement` | `popular` hoặc `new_user` |
| `computed_at` | Lần job chạy gần nhất; `null` nếu chưa chạy |
| `items[].score` | Điểm phổ biến; `0` nếu chưa có tương tác |

Mã lỗi: `401` token sai; `422` tham số sai (`limit` ngoài 1–50, `max_price < 1`).

### 5.4. Log

Mỗi lần gọi ghi:

- `recommendation_requests`: `placement`, `source`, `fallback_reason`, `max_price`, `requested_count`, `returned_count`, `latency_ms`, `session_id` và `user_id` (`NULL` nếu người dùng tắt cá nhân hóa).
- `recommendation_items`: `rank`, `product_id`, `score`, `price_at_time`.

## 6. Đang dùng ở đâu

| Nơi | Cách dùng |
| --- | --- |
| Web, trang chủ, khối "Đang thịnh hành" (`apps/web/src/buyer/BuyerHomePage.tsx`) | `api.popularProducts()` gọi `/recommendations/popular`; gửi `impression`/`click` kèm `rec_request_id`, `placement: 'popular'` |
| `/recommendations/home`, `/products/{id}/similar` (`discovery/recommendations`) | Gọi `popular.ranked()` khi fallback và để bù cho đủ số lượng |
| `/recommendations/new-user` | **Chưa có nơi nào gọi.** Đề xuất: dùng `new_user_mix()` cho `cold_start` / `guest` ở `/recommendations/home` để khối gợi ý của người mới khác khối "Đang thịnh hành" |

## 7. Chạy và kiểm thử

```bash
cd apps/backend
.venv/bin/python scripts/compute_popularity.py              # tính một lần
.venv/bin/python scripts/compute_popularity.py --every 15   # chạy cạnh backend
.venv/bin/python -m pytest -q tests/test_popular.py         # 15 test
```

Windows: thay `.venv/bin/python` bằng `.venv\Scripts\python`.

DB tạo trước khi có migration 006 (PowerShell không dùng được `<`):

```powershell
docker cp apps/backend/migrations/006_popularity_unique_counts.sql ecommerce-db:/tmp/006.sql
docker exec ecommerce-db psql -U ecommerce -d ecommerce -f /tmp/006.sql
```

### Dữ liệu mẫu để thử

```bash
.venv/bin/python scripts/seed_catalog.py          # ~1.750 sản phẩm Tiki thật
.venv/bin/python scripts/simulate_activity.py     # 45 ngày hoạt động giả lập
.venv/bin/python scripts/compute_popularity.py
```

`simulate_activity.py` cài sẵn các tình huống, ghi ra `seed_data/scenarios.json`:

| Tình huống | Kỳ vọng | Kết quả đo |
| --- | --- | --- |
| `trending`: ít bán, tăng mạnh 5 ngày gần đây | Lên top | Phần lớn trong top 60 |
| `faded`: hot 25+ ngày trước, gần đây im | Tụt | Ngoài top 700 |
| `bot`: 1 phiên xem/bấm lặp hàng trăm lần | Không lên top | Ngoài hạng 800 |
| `cancelled`: nhiều đơn, phần lớn bị hủy | Đơn hủy không tính | `orders_30d` chỉ đếm đơn hợp lệ |
| `hot_inactive`, `hot_out_of_stock` | Không xuất hiện | Bị bộ lọc loại |

### Test (`tests/test_popular.py`)

| Nhóm | Test |
| --- | --- |
| Công thức | Hàng mới hot thắng hàng cũ to hơn; bot chỉ tính 1; chỉ đơn hợp lệ, đơn hủy sau đó bị trừ; ngoài 30 ngày bị bỏ; đánh giá Bayes; đúng trọng số |
| Đọc | Lọc hàng ẩn / hết hàng / vượt ngân sách, hàng chưa có điểm vẫn có; giới hạn shop; danh mục cha + `exclude`; người mới luân phiên danh mục và ổn định theo seed; chạy được khi job chưa chạy lần nào |
| API | Khách nhận thẻ đúng thứ tự + log; người tắt cá nhân hóa cùng danh sách, log không có `user_id`; ngân sách và mã lỗi 401/422; `new-user` ổn định theo `X-Session-Id` |

## 8. Giới hạn và hướng phát triển

- Trọng số (1 / 0.5 / 3 / 10) và chu kỳ 7 ngày chọn theo thiết kế, chưa tinh chỉnh bằng dữ liệu thật. Có thể chỉnh dựa trên CTR đo từ `recommendation_requests` và event `click`.
- Hàng mới đăng chưa có tương tác thì điểm 0 (chỉ được xếp sau theo độ mới), chưa có ưu tiên riêng cho hàng mới.
- Khách nhận diện bằng `session_id`: bot đổi session liên tục vẫn lách được; cần rate limit hoặc phát hiện bot ở tầng ghi event.
- `order_count` đếm số đơn, không đếm số món, để tránh một người mua sỉ đẩy điểm (`units_sold` vẫn lưu để báo cáo).
- Job tính lại cả 30 ngày mỗi lần: đủ nhanh ở quy mô hiện tại; dữ liệu lớn hơn nhiều thì chuyển sang chỉ tính lại vài ngày gần nhất + tính lại toàn bộ mỗi đêm.

## 9. File liên quan

| File | Vai trò |
| --- | --- |
| `apps/backend/src/discovery/popular/scoring.py` | Job tính điểm |
| `apps/backend/src/discovery/popular/service.py` | Lọc, sắp xếp, người mới, thẻ, log |
| `apps/backend/src/discovery/popular/routes.py` | 2 API |
| `apps/backend/src/discovery/popular/schema.py` | Schema response |
| `apps/backend/scripts/compute_popularity.py` | Chạy job |
| `apps/backend/migrations/006_popularity_unique_counts.sql` | 2 cột đếm người khác nhau + index |
| `apps/backend/tests/test_popular.py` | 15 test |
| `apps/backend/openapi.yaml` | Tag `recommendations`, schema `PopularProduct`, `RecommendationList` |
| `docs/Database_Tables.md` | Mô tả cột `product_daily_stats`, `product_popularity` |
