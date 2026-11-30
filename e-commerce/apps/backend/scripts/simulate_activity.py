"""Giả lập hoạt động mua sắm trên catalog đã nạp bằng seed_catalog.py (chỉ DB local).

    cd apps/backend
    .venv/bin/python scripts/simulate_activity.py              # Windows: .venv\\Scripts\\python ...
    .venv/bin/python scripts/simulate_activity.py --reset      # xóa dữ liệu giả lập cũ rồi sinh lại
    .venv/bin/python scripts/simulate_activity.py --clear      # chỉ xóa (trước khi seed_catalog.py --prune)

Sinh trong DAYS ngày gần nhất (tính tới lúc chạy):
- người mua (buyer.sim<n>@example.com, mật khẩu BUYER_PASSWORD), khoảng 10% tắt cá nhân hóa;
- phiên duyệt của người mua và khách: search, filter, impression, click, product_view, view_review,
  add_to_cart, remove_from_cart, purchase (người tắt cá nhân hóa không có event nào, như SPEC-10);
- giỏ hàng bỏ dở, checkout -> order -> payment/allocation, đơn chuyển paid/shipping/completed/cancelled
  theo thời gian, đơn hủy được hoàn tiền giống orders/cancellation.py;
- đánh giá cho đơn completed, nội dung lấy từ đánh giá thật của chính sản phẩm đó trên Tiki;
- rating_avg/rating_count của sản phẩm tính lại từ đánh giá visible.

Mức quan tâm mỗi sản phẩm dựa trên quantity_sold và điểm của Tiki, rồi cài thêm các tình huống để
kiểm thử Popular (in ra cuối và ghi seed_data/scenarios.json):
  trending   ít bán trước đây nhưng tăng mạnh 5 ngày gần nhất  -> phải lên top nhờ time decay
  faded      từng rất hot 25+ ngày trước, gần đây im           -> phải tụt hạng
  bot        một phiên xem lặp hàng trăm lần trong 1 ngày      -> unique_viewers chặn được
  cancelled  nhiều đơn nhưng phần lớn bị hủy                   -> không được tính là đơn hợp lệ
  hot_inactive / hot_out_of_stock: rất hot nhưng shop ẩn / hết hàng -> bộ lọc eligibility phải loại

Không trừ tồn kho: số lượng trong inventories coi là tồn hiện tại sau các đơn lịch sử này.
Mọi event giả lập có client_event_id bắt đầu bằng 5eed5eed- để --reset xóa đúng phần giả lập.
"""
import argparse
import bisect
import collections
import hashlib
import itertools
import json
import math
import random
import uuid
from datetime import datetime, timedelta, timezone

import seed_common as sc  # noqa: E402  (thêm src/ vào sys.path)

from sqlalchemy import text  # noqa: E402

BUYER_PASSWORD = "Buyer12345"
BUYER_EMAIL = "buyer.sim{:04d}@example.com"
BUYER_EMAIL_LIKE = "buyer.sim%@example.com"
EVENT_PREFIX = 0x5EED5EED
OPT_OUT_RATE = 0.10
VN = timezone(timedelta(hours=7))

LAST_NAMES = ["Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Huỳnh", "Phan", "Vũ", "Võ", "Đặng", "Bùi", "Đỗ",
              "Hồ", "Ngô", "Dương", "Lý"]
MIDDLE_NAMES = ["Văn", "Thị", "Minh", "Ngọc", "Thanh", "Quốc", "Gia", "Hữu", "Thu", "Đức", "Khánh", "Bảo"]
FIRST_NAMES = ["An", "Bình", "Châu", "Dũng", "Giang", "Hà", "Hải", "Hạnh", "Hiếu", "Hoa", "Hùng", "Hương",
               "Khoa", "Lan", "Linh", "Long", "Mai", "Nam", "Nga", "Nhung", "Phong", "Phúc", "Quân", "Quỳnh",
               "Sơn", "Tâm", "Thảo", "Thắng", "Trang", "Trung", "Tú", "Tuấn", "Uyên", "Việt", "Vy", "Yến"]
STREETS = ["Lê Lợi", "Trần Hưng Đạo", "Nguyễn Trãi", "Hai Bà Trưng", "Lý Thường Kiệt", "Điện Biên Phủ",
           "Cách Mạng Tháng 8", "Nguyễn Văn Linh", "Phạm Văn Đồng", "Láng Hạ", "Cầu Giấy", "Võ Văn Tần"]
LOCAL_HOUR_WEIGHTS = [1, 1, 1, 1, 1, 2, 3, 5, 6, 7, 8, 9, 10, 8, 7, 7, 8, 9, 10, 12, 14, 15, 12, 6]
FALLBACK_REVIEWS = {5: ["Sản phẩm tốt, giao hàng nhanh.", "Rất hài lòng, sẽ ủng hộ shop tiếp."],
                    4: ["Hàng ổn so với giá.", "Sản phẩm dùng được, đóng gói cẩn thận."],
                    3: ["Tạm được, chưa như mong đợi lắm.", "Bình thường."],
                    2: ["Chất lượng chưa tốt.", "Không giống mô tả lắm."],
                    1: ["Không hài lòng với sản phẩm.", "Hàng lỗi, thất vọng."]}
DEFAULT_RATINGS = {5: 65, 4: 20, 3: 9, 2: 3, 1: 3}


# ---------------------------------------------------------------------------------------------------
# Đọc catalog
# ---------------------------------------------------------------------------------------------------
def load_catalog(conn, now: datetime):
    """Sản phẩm đã seed (khớp lại với CSV theo id uuid5) kèm số liệu Tiki để làm mức quan tâm."""
    rows = {str(sc.seed_uuid("product", r["product_id"])): r for r in sc.read_csv("products.csv")}
    db = conn.execute(text("""
        SELECT p.id, p.name, p.price, p.status, p.created_at, p.shop_id, p.category_id, c.slug,
               COALESCE(i.quantity, 0) AS stock
          FROM products p JOIN categories c ON c.id = p.category_id
          LEFT JOIN inventories i ON i.product_id = p.id
         ORDER BY p.id""")).mappings().all()
    products = []
    for p in db:
        src = rows.get(str(p["id"]))
        if src is None:
            continue                                  # sản phẩm do người dùng tự tạo: không đụng tới
        sold = max(int(float(src["quantity_sold"] or 0)), 0)
        rating = float(src["rating_average"] or 0)
        products.append(dict(p, tiki_id=src["product_id"], sold=sold, tiki_rating=rating,
                             quality=rating / 5 if rating > 0 else 0.85,
                             base=(1 + math.log1p(sold)) * (0.6 + 0.08 * rating if rating > 0 else 0.9)))
    if not products:
        raise SystemExit("Chưa có sản phẩm seed. Hãy chạy scripts/seed_catalog.py trước.")
    return products


def load_reviews():
    by_product = collections.defaultdict(lambda: collections.defaultdict(list))
    ratings = collections.defaultdict(list)
    for r in sc.read_csv("reviews.csv"):
        try:
            stars = int(r["rating"])
        except ValueError:
            continue
        if not 1 <= stars <= 5:
            continue
        pid = str(sc.seed_uuid("product", r["product_id"]))
        ratings[pid].append(stars)
        body = (r["content"] or "").strip() or (r["title"] or "").strip()
        if body:
            by_product[pid][stars].append(body[:2000])
    return by_product, ratings


# ---------------------------------------------------------------------------------------------------
# Tình huống kiểm thử Popular
# ---------------------------------------------------------------------------------------------------
def pick_scenarios(products, rng: random.Random, now: datetime) -> dict[str, list]:
    old = [p for p in products if p["status"] == "active" and p["stock"] > 0
           and p["created_at"] < now - timedelta(days=60)]
    by_sold = sorted(old, key=lambda p: -p["sold"])
    used: set = set()

    def take(pool, n):
        chosen = [p for p in pool if p["id"] not in used][:n]
        used.update(p["id"] for p in chosen)
        return chosen

    quiet = [p for p in old if p["sold"] < 20]
    rng.shuffle(quiet)
    return {
        "faded": take(by_sold[:80], 12),
        "trending": take(quiet, 12),
        "bot": take(rng.sample(quiet, min(len(quiet), 60)), 3),
        "cancelled": take(by_sold[80:300], 5),
        "hot_inactive": [p for p in products if p["status"] == "inactive"][:5],
        "hot_out_of_stock": [p for p in products if p["status"] == "active" and p["stock"] == 0][:5],
    }


def interest(p, day_ago: float, roles: set) -> float:
    """Mức quan tâm của sản phẩm tại thời điểm cách hiện tại day_ago ngày."""
    age_at = (p["now"] - p["created_at"]).total_seconds() / 86400 - day_ago
    if age_at < 0:
        return 0.0                                     # chưa đăng bán
    w = p["base"] * (2.0 if age_at < 7 else 1.0)       # hàng mới được chú ý hơn một chút
    if "trending" in roles:
        w = p["base"] * 10 + 60 if day_ago < 5 else p["base"] * 0.3
    if "faded" in roles:
        w *= 5 if day_ago > 25 else 0.03
    if "cancelled" in roles:
        w *= 3
    if roles & {"hot_inactive", "hot_out_of_stock"}:
        w = (p["base"] + 6) * 4 if day_ago > 2 else 0.0
    elif p["status"] == "inactive" and day_ago < 3:
        w = 0.0
    return w


class Picker:
    """Chọn sản phẩm theo mức quan tâm của ngày, toàn sàn hoặc trong một danh mục."""

    def __init__(self, products, days: int):
        self.cache = {}
        self.products, self.days = products, days

    def _table(self, day: int, slug: str | None):
        key = (day, slug)
        if key not in self.cache:
            pool = [p for p in self.products if slug is None or p["slug"] == slug]
            weights = [interest(p, day + 0.5, p["roles"]) for p in pool]
            self.cache[key] = (pool, list(itertools.accumulate(weights)))
        return self.cache[key]

    def pick(self, rng, day: int, slug: str | None = None):
        pool, cum = self._table(day, slug)
        if not pool or cum[-1] <= 0:
            if slug is not None:
                return self.pick(rng, day)
            return None
        return pool[bisect.bisect(cum, rng.random() * cum[-1])]


# ---------------------------------------------------------------------------------------------------
# Bộ sinh
# ---------------------------------------------------------------------------------------------------
class Simulator:
    def __init__(self, rng, now, days, products, provinces, review_text, review_ratings):
        self.rng, self.now, self.days = rng, now, days
        self.products, self.provinces = products, provinces
        self.review_text, self.review_ratings = review_text, review_ratings
        self.picker = Picker(products, days)
        self.slugs = sorted({p["slug"] for p in products})
        self.slug_weight = collections.Counter()
        for p in products:
            self.slug_weight[p["slug"]] += p["base"]
        self.users, self.privacy, self.events = [], [], []
        self.checkouts, self.orders, self.items, self.payments, self.allocations = [], [], [], [], []
        self.reviews, self.cart = [], {}
        self.bought = collections.defaultdict(set)

    # -- tiện ích ------------------------------------------------------------------------------------
    def uid(self) -> uuid.UUID:
        return uuid.UUID(int=self.rng.getrandbits(128))

    def event_id(self) -> uuid.UUID:
        return uuid.UUID(int=(EVENT_PREFIX << 96) | self.rng.getrandbits(96))

    def moment(self, day: int) -> datetime:
        """Thời điểm ngẫu nhiên trong ngày day (0 = hôm nay), giờ cao điểm buổi tối giờ VN."""
        base = (self.now - timedelta(days=day)).astimezone(VN).replace(hour=0, minute=0, second=0,
                                                                         microsecond=0)
        hour = self.rng.choices(range(24), LOCAL_HOUR_WEIGHTS)[0]
        t = base + timedelta(hours=hour, seconds=self.rng.uniform(0, 3600))
        return min(t.astimezone(timezone.utc), self.now - timedelta(minutes=5))

    def event(self, kind, t, session, user=None, **cols):
        self.events.append(dict(client_event_id=self.event_id(), event_type=kind, session_id=session,
                                user_id=user, occurred_at=t, **cols))

    # -- người mua -----------------------------------------------------------------------------------
    def make_buyers(self, n: int, password_hash: str):
        buyers = []
        for i in range(1, n + 1):
            r = random.Random(f"buyer:{i}")
            name = f"{r.choice(LAST_NAMES)} {r.choice(MIDDLE_NAMES)} {r.choice(FIRST_NAMES)}"
            joined = self.now - timedelta(days=r.uniform(1, self.days + 300))
            opted_out = r.random() < OPT_OUT_RATE
            k = r.choice([1, 1, 2, 2, 3])
            likes = r.choices(self.slugs, [self.slug_weight[s] for s in self.slugs], k=k)
            province_code, province_name = r.choice(self.provinces)
            b = dict(id=sc.seed_uuid("sim_buyer", i), email=BUYER_EMAIL.format(i), full_name=name,
                     created_at=joined, opted_out=opted_out, likes=likes,
                     activity=r.lognormvariate(0, 0.9),   # có người mua nhiều, phần lớn mua ít
                     phone="09" + "".join(str(r.randint(0, 9)) for _ in range(8)),
                     address=f"{r.randint(1, 300)} {r.choice(STREETS)}, {province_name}")
            buyers.append(b)
            self.users.append(dict(id=b["id"], email=b["email"], pw=password_hash, full_name=name,
                                   created_at=joined))
            self.privacy.append(dict(user_id=b["id"], enabled=not opted_out,
                                     updated_at=joined + timedelta(hours=1)))
        return buyers

    # -- một phiên duyệt -----------------------------------------------------------------------------
    def session(self, day: int, buyer: dict | None):
        rng = self.rng
        sid, t = self.uid(), self.moment(day)
        user = buyer["id"] if buyer else None
        track = buyer is None or not buyer["opted_out"]
        log = self.event if track else (lambda *a, **k: None)
        if day == 0 and t > self.now - timedelta(minutes=10):
            return
        if buyer and buyer["created_at"] > t:
            return

        slug = rng.choice(buyer["likes"]) if buyer and rng.random() < 0.75 else None
        placement, search_id = "home", None
        mode = rng.random()
        if mode < 0.30:                                     # tìm kiếm
            seed_product = self.picker.pick(rng, day, slug)
            if seed_product is None:
                return
            words = sc.fold(seed_product["name"]).split()[:rng.randint(2, 3)]
            query = " ".join(words)[:200]
            search_id = self.event_id()
            self.events.append(dict(client_event_id=search_id, event_type="search", session_id=sid,
                                    user_id=user, occurred_at=t, search_query=query)) if track else None
            placement, slug = "search", seed_product["slug"]
        elif mode < 0.55 and slug:                          # vào danh mục, đôi khi lọc giá
            placement = "category"
            cat_id = next(p["category_id"] for p in self.products if p["slug"] == slug)
            log("filter", t, sid, user, category_id=cat_id,
                filters=json.dumps({"max_price": rng.choice([200000, 500000, 1000000, 5000000])})
                if rng.random() < 0.3 else None)
        elif mode < 0.70:
            placement = "popular"

        cart_now = []
        for step in range(rng.choices([1, 2, 3, 4, 6, 9], [30, 25, 18, 12, 10, 5])[0]):
            t += timedelta(seconds=rng.uniform(5, 120))
            p = self.picker.pick(rng, day, slug if rng.random() < 0.8 else None)
            if p is None or t >= self.now:
                break
            pos = rng.choices(range(10), [10, 8, 7, 6, 5, 4, 3, 3, 2, 2])[0]
            for k in range(min(8, pos + 3)):                # các sản phẩm khác cùng được hiển thị
                if k == pos:
                    continue
                q = self.picker.pick(rng, day, slug)
                if q is not None:
                    log("impression", t, sid, user, product_id=q["id"], placement=placement, position=k,
                        search_event_id=search_id)
            log("impression", t, sid, user, product_id=p["id"], placement=placement, position=pos,
                search_event_id=search_id)
            log("click", t, sid, user, product_id=p["id"], placement=placement, position=pos,
                search_event_id=search_id)
            t += timedelta(seconds=1)
            dwell = int(rng.lognormvariate(10.2, 0.8))     # trung vị ~27 giây
            log("product_view", t, sid, user, product_id=p["id"], category_id=p["category_id"],
                placement="product_detail", dwell_ms=dwell)
            if rng.random() < 0.15:
                log("view_review", t + timedelta(seconds=5), sid, user, product_id=p["id"])
            if buyer and rng.random() < 0.16 * p["quality"]:   # hàng đã ẩn có interest = 0 ở 3 ngày gần nhất
                qty = rng.choices([1, 2, 3], [85, 12, 3])[0]
                log("add_to_cart", t + timedelta(seconds=dwell / 1000), sid, user, product_id=p["id"],
                    quantity=qty, unit_price=p["price"], placement="product_detail")
                cart_now.append((p, qty, t + timedelta(seconds=dwell / 1000)))

        if not cart_now:
            return
        t = max(c[2] for c in cart_now) + timedelta(minutes=rng.uniform(1, 15))
        if rng.random() < 0.15 and len(cart_now) > 1:      # bỏ bớt một món khỏi giỏ
            p, qty, _ = cart_now.pop(rng.randrange(len(cart_now)))
            log("remove_from_cart", t, sid, user, product_id=p["id"], quantity=qty, unit_price=p["price"],
                placement="cart")
        unique = {}
        for p, qty, _ in cart_now:
            unique[p["id"]] = (p, unique.get(p["id"], (p, 0))[1] + qty)
        cart_now = list(unique.values())
        buy_rate = 0.55 if day > 0 else 0.3
        if t < self.now and rng.random() < buy_rate and all(p["stock"] > 0 or "hot_out_of_stock" in p["roles"]
                                                             for p, _ in cart_now):
            self.checkout(buyer, cart_now, t, sid, track)
        elif day < 10:                                      # giỏ bỏ dở còn lại tới hiện tại
            for p, qty in cart_now:
                self.cart[(buyer["id"], p["id"])] = dict(user_id=buyer["id"], product_id=p["id"],
                                                         quantity=qty, unit_price_at_add=p["price"],
                                                         created_at=t, updated_at=t)

    # -- đặt hàng ------------------------------------------------------------------------------------
    def checkout(self, buyer, lines, t, sid, track):
        rng = self.rng
        cid, key = self.uid(), str(self.uid())
        by_shop = collections.defaultdict(list)
        for p, qty in lines:
            by_shop[p["shop_id"]].append((p, qty))
        total = sum(p["price"] * q for p, q in lines)
        self.checkouts.append(dict(id=cid, buyer_id=buyer["id"], idempotency_key=key,
                                   request_hash=hashlib.sha256(key.encode()).hexdigest(), total_amount=total,
                                   created_at=t))
        pay_id = self.uid()
        refunded = 0
        for shop_id, shop_lines in sorted(by_shop.items(), key=lambda x: str(x[0])):
            oid = self.uid()
            amount = sum(p["price"] * q for p, q in shop_lines)
            cancel_p = 0.70 if any("cancelled" in p["roles"] for p, _ in shop_lines) else 0.06
            o = dict(id=oid, checkout_id=cid, buyer_id=buyer["id"], shop_id=shop_id, status="paid",
                     total_amount=amount, shipping_name=buyer["full_name"], shipping_phone=buyer["phone"],
                     shipping_address=buyer["address"], paid_at=t, shipped_at=None, completed_at=None,
                     cancelled_at=None, cancelled_by=None, created_at=t, updated_at=t)
            alloc = dict(id=self.uid(), payment_id=pay_id, order_id=oid, amount=amount, status="captured",
                         refunded_at=None, created_at=t)
            if rng.random() < cancel_p:
                at = t + timedelta(hours=rng.uniform(0.2, 30))
                if at < self.now:
                    o.update(status="cancelled", cancelled_at=at, updated_at=at,
                             cancelled_by=rng.choices(["buyer", "seller"], [75, 25])[0])
                    alloc.update(status="refunded", refunded_at=at)
                    refunded += amount
            if o["status"] == "paid":
                shipped = t + timedelta(hours=rng.uniform(6, 48))
                if shipped < self.now:
                    o.update(status="shipping", shipped_at=shipped, updated_at=shipped)
                    done = shipped + timedelta(hours=rng.uniform(24, 96))
                    if done < self.now:
                        o.update(status="completed", completed_at=done, updated_at=done)
            self.orders.append(o)
            self.allocations.append(alloc)
            for p, qty in shop_lines:
                item_id = self.uid()
                self.items.append(dict(id=item_id, order_id=oid, product_id=p["id"], product_name=p["name"],
                                       unit_price=p["price"], quantity=qty, line_total=p["price"] * qty,
                                       created_at=t))
                if track:
                    self.event("purchase", t, sid, buyer["id"], product_id=p["id"], order_id=oid, quantity=qty,
                               unit_price=p["price"], is_repeat=p["id"] in self.bought[buyer["id"]])
                self.bought[buyer["id"]].add(p["id"])
                if o["status"] == "completed":
                    self.maybe_review(buyer, p, item_id, o["completed_at"])
        self.payments.append(dict(id=pay_id, checkout_id=cid, buyer_id=buyer["id"], amount=total,
                                  refunded_amount=refunded, paid_at=t, created_at=t,
                                  updated_at=max([t] + [a["refunded_at"] for a in self.allocations[-len(by_shop):]
                                                        if a["refunded_at"]])))

    def maybe_review(self, buyer, p, item_id, completed_at):
        rng = self.rng
        if rng.random() > 0.25 + 0.2 * p["quality"]:
            return
        at = completed_at + timedelta(hours=rng.uniform(2, 240))
        if at >= self.now:
            return
        real = self.review_ratings.get(str(p["id"]))
        if real:
            stars = rng.choice(real)
        else:
            stars = rng.choices(list(DEFAULT_RATINGS), list(DEFAULT_RATINGS.values()))[0]
        texts = self.review_text.get(str(p["id"]), {}).get(stars)
        content = rng.choice(texts) if texts else (rng.choice(FALLBACK_REVIEWS[stars]) if rng.random() < 0.6
                                                   else None)
        self.reviews.append(dict(id=self.uid(), order_item_id=item_id, product_id=p["id"], user_id=buyer["id"],
                                 rating=stars, content=content, created_at=at))

    # -- bot -----------------------------------------------------------------------------------------
    def bot(self, p, day: int):
        sid, t = self.uid(), self.moment(day)
        for _ in range(self.rng.randint(250, 400)):
            t += timedelta(seconds=self.rng.uniform(1, 6))
            self.event("click", t, sid, None, product_id=p["id"], placement="other", position=0)
            self.event("product_view", t, sid, None, product_id=p["id"], category_id=p["category_id"],
                       placement="product_detail", dwell_ms=self.rng.randint(200, 1500))

    def run(self, buyers, sessions_per_day: int, bots):
        rng = self.rng
        weights = [b["activity"] for b in buyers]
        for day in range(self.days - 1, -1, -1):
            weekday = (self.now - timedelta(days=day)).astimezone(VN).weekday()
            n = int(sessions_per_day * (1.25 if weekday >= 5 else 1.0) * rng.uniform(0.85, 1.15))
            for _ in range(n):
                buyer = rng.choices(buyers, weights)[0] if rng.random() < 0.6 else None
                self.session(day, buyer)
        for i, p in enumerate(bots):
            self.bot(p, 1 + i)


# ---------------------------------------------------------------------------------------------------
# Ghi DB
# ---------------------------------------------------------------------------------------------------
def reset(conn) -> None:
    buyers = "(SELECT id FROM users WHERE email LIKE :like)"
    p = {"like": BUYER_EMAIL_LIKE}
    for sql in (
        f"DELETE FROM reviews WHERE user_id IN {buyers}",
        f"DELETE FROM payment_allocations WHERE payment_id IN (SELECT id FROM payments WHERE buyer_id IN {buyers})",
        f"DELETE FROM payments WHERE buyer_id IN {buyers}",
        f"DELETE FROM order_items WHERE order_id IN (SELECT id FROM orders WHERE buyer_id IN {buyers})",
        f"DELETE FROM orders WHERE buyer_id IN {buyers}",
        f"DELETE FROM checkouts WHERE buyer_id IN {buyers}",
        f"DELETE FROM cart_items WHERE user_id IN {buyers}",
        "DELETE FROM behavior_events WHERE client_event_id::text LIKE '5eed5eed-%'",
        "DELETE FROM users WHERE email LIKE :like",
        "DELETE FROM product_daily_stats",
        "DELETE FROM product_popularity",
    ):
        conn.execute(text(sql), p)
    recompute_ratings(conn)


def recompute_ratings(conn) -> None:
    conn.execute(text("""
        UPDATE products p SET rating_avg = COALESCE(r.avg, 0), rating_count = COALESCE(r.n, 0), updated_at = now()
          FROM products p2
          LEFT JOIN (SELECT product_id, round(avg(rating)::numeric, 2) AS avg, count(*) AS n
                       FROM reviews WHERE status = 'visible' GROUP BY product_id) r ON r.product_id = p2.id
         WHERE p.id = p2.id AND (p.rating_avg, p.rating_count) IS DISTINCT FROM (COALESCE(r.avg, 0), COALESCE(r.n, 0))
    """))


EVENT_COLS = ["client_event_id", "event_type", "user_id", "session_id", "product_id", "category_id", "order_id",
              "search_event_id", "placement", "position", "search_query", "filters", "dwell_ms", "quantity",
              "unit_price", "is_repeat", "occurred_at", "received_at"]


def write(conn, sim: Simulator) -> dict:
    def run(sql, rows):
        if rows:
            conn.execute(text(sql), rows)
        return len(rows)

    n = {}
    n["users"] = run("""INSERT INTO users (id, email, password_hash, full_name, role, status, email_verified_at,
                                           created_at, updated_at)
                        VALUES (:id, :email, :pw, :full_name, 'buyer', 'active', :created_at, :created_at,
                                :created_at)""", sim.users)
    run("""INSERT INTO privacy_settings (user_id, personalization_enabled, updated_at)
           VALUES (:user_id, :enabled, :updated_at)""", sim.privacy)
    n["checkouts"] = run("""INSERT INTO checkouts (id, buyer_id, idempotency_key, request_hash, total_amount, created_at)
                            VALUES (:id, :buyer_id, :idempotency_key, :request_hash, :total_amount, :created_at)""",
                         sim.checkouts)
    n["orders"] = run("""INSERT INTO orders (id, checkout_id, buyer_id, shop_id, status, total_amount, shipping_name,
                                             shipping_phone, shipping_address, paid_at, shipped_at, completed_at,
                                             cancelled_at, cancelled_by, created_at, updated_at)
                         VALUES (:id, :checkout_id, :buyer_id, :shop_id, :status, :total_amount, :shipping_name,
                                 :shipping_phone, :shipping_address, :paid_at, :shipped_at, :completed_at,
                                 :cancelled_at, :cancelled_by, :created_at, :updated_at)""", sim.orders)
    n["order_items"] = run("""INSERT INTO order_items (id, order_id, product_id, product_name, unit_price, quantity,
                                                       line_total, created_at)
                              VALUES (:id, :order_id, :product_id, :product_name, :unit_price, :quantity,
                                      :line_total, :created_at)""", sim.items)
    n["payments"] = run("""INSERT INTO payments (id, checkout_id, buyer_id, method, status, amount, refunded_amount,
                                                 attempt_count, paid_at, created_at, updated_at)
                           VALUES (:id, :checkout_id, :buyer_id, 'simulated', 'succeeded', :amount,
                                   :refunded_amount, 1, :paid_at, :created_at, :updated_at)""", sim.payments)
    run("""INSERT INTO payment_allocations (id, payment_id, order_id, amount, status, refunded_at, created_at)
           VALUES (:id, :payment_id, :order_id, :amount, :status, :refunded_at, :created_at)""", sim.allocations)
    n["reviews"] = run("""INSERT INTO reviews (id, order_item_id, product_id, user_id, rating, content, status,
                                               created_at, updated_at)
                          VALUES (:id, :order_item_id, :product_id, :user_id, :rating, :content, 'visible',
                                  :created_at, :created_at)""", sim.reviews)
    n["cart_items"] = run("""INSERT INTO cart_items (user_id, product_id, quantity, unit_price_at_add, created_at,
                                                     updated_at)
                             VALUES (:user_id, :product_id, :quantity, :unit_price_at_add, :created_at,
                                     :updated_at)""", list(sim.cart.values()))

    raw = conn.connection.driver_connection              # psycopg 3, cùng transaction với conn
    with raw.cursor().copy(f"COPY behavior_events ({', '.join(EVENT_COLS)}) FROM STDIN") as copy:
        for e in sorted(sim.events, key=lambda e: e["occurred_at"]):
            received = e["occurred_at"] + timedelta(milliseconds=sim.rng.randint(30, 900))
            copy.write_row([e.get(c) for c in EVENT_COLS[:-1]] + [received])
    n["behavior_events"] = len(sim.events)
    recompute_ratings(conn)
    return n


# ---------------------------------------------------------------------------------------------------
def main() -> None:
    sc.utf8_console()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--reset", action="store_true", help="xóa dữ liệu giả lập cũ trước khi sinh")
    ap.add_argument("--clear", action="store_true", help="chỉ xóa dữ liệu giả lập rồi dừng, không sinh mới")
    ap.add_argument("--buyers", type=int, default=800)
    ap.add_argument("--days", type=int, default=45)
    ap.add_argument("--sessions-per-day", type=int, default=220)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    sc.require_local_db()
    from accounts.authentication import hash_password
    from db import engine

    now = datetime.now(timezone.utc)
    rng = random.Random(args.seed)
    with engine.begin() as conn:
        existing = conn.execute(text("SELECT count(*) FROM users WHERE email LIKE :l"),
                                {"l": BUYER_EMAIL_LIKE}).scalar()
        if existing and not (args.reset or args.clear):
            raise SystemExit(f"Đã có {existing} người mua giả lập. Chạy lại với --reset để sinh mới.")
        if args.reset or args.clear:
            reset(conn)
            print("Đã xóa dữ liệu giả lập cũ.")
        if args.clear:
            return

        products = load_catalog(conn, now)
        scenarios = pick_scenarios(products, rng, now)
        roles = collections.defaultdict(set)
        for name, chosen in scenarios.items():
            for p in chosen:
                roles[p["id"]].add(name)
        for p in products:
            p["roles"], p["now"] = roles[p["id"]], now
        provinces = [tuple(r) for r in conn.execute(text("SELECT code, name FROM provinces ORDER BY code"))]
        review_text, review_ratings = load_reviews()

        sim = Simulator(rng, now, args.days, products, provinces, review_text, review_ratings)
        buyers = sim.make_buyers(args.buyers, hash_password(BUYER_PASSWORD))
        sim.run(buyers, args.sessions_per_day, scenarios["bot"])
        counts = write(conn, sim)

    status = collections.Counter(o["status"] for o in sim.orders)
    print("Đã sinh: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    print("Đơn theo trạng thái: " + ", ".join(f"{k}={v}" for k, v in sorted(status.items())))
    print("Event theo loại: " + ", ".join(f"{k}={v}" for k, v in
                                          collections.Counter(e["event_type"] for e in sim.events).most_common()))
    print(f"Người mua tắt cá nhân hóa: {sum(b['opted_out'] for b in buyers)}/{len(buyers)}")
    report = {name: [{"id": str(p["id"]), "name": p["name"]} for p in chosen] for name, chosen in scenarios.items()}
    out = sc.DATA_DIR.parent / "scenarios.json"
    out.write_text(json.dumps({"generated_at": now.isoformat(), **report}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"Tình huống kiểm thử Popular (chi tiết trong {out.relative_to(sc.BACKEND_DIR)}):")
    for name, chosen in report.items():
        print(f"  {name:<17}{len(chosen):>3}  vd: {chosen[0]['name'][:60] if chosen else '-'}")
    print(f"Đăng nhập người mua: {BUYER_EMAIL.format(1)} / {BUYER_PASSWORD}")


if __name__ == "__main__":
    main()
