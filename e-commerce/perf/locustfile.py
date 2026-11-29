"""Kiểm thử tải E-Market API (B8 — Locust).

Hai kiểu người dùng chạy song song:
- Browser (80%): tìm kiếm, xem chi tiết, sản phẩm tương tự, danh sách Phổ biến, gửi sự kiện — không đăng nhập.
- Buyer (20%): đăng ký tài khoản riêng, xem gợi ý trang chủ, thêm vào giỏ, checkout có Idempotency-Key, xem đơn.

Chạy (backend riêng cho đo tải, tắt rate limit — xem perf/README.md):
    locust -f perf/locustfile.py --host http://localhost:5001 --headless -u 50 -r 10 -t 2m \
           --csv perf/results/run --html perf/results/run.html
"""
import random
import uuid

from locust import HttpUser, between, task

TERMS = ["tai nghe", "ao thun", "sach", "binh giu nhiet", "op lung", "noi chien", "giay", "balo", "sac du phong", "quan"]
BUDGETS = [None, 200_000, 500_000, 1_000_000]


class Browser(HttpUser):
    weight = 8
    wait_time = between(0.5, 2)

    def on_start(self):
        self.session = str(uuid.uuid4())
        self.products: list[str] = []

    @task(4)
    def search(self):
        params = {"q": random.choice(TERMS), "limit": 12}
        if random.random() < 0.3:
            params["max_price"] = random.choice([200_000, 500_000])
        with self.client.get("/api/v2/products", params=params, name="GET /api/v2/products?q", catch_response=True) as r:
            if r.ok:
                self.products = [i["id"] for i in r.json()["items"]] or self.products

    @task(3)
    def detail(self):
        if not self.products:
            return self.search()
        pid = random.choice(self.products)
        self.client.get(f"/api/v2/products/{pid}", name="GET /api/v2/products/{id}")
        self.client.get(f"/api/v1/products/{pid}/similar", params={"limit": 4}, name="GET /products/{id}/similar",
                        headers={"X-Session-Id": self.session})
        self.client.post("/api/v1/events", name="POST /events", headers={"X-Session-Id": self.session},
                         json={"events": [{"client_event_id": str(uuid.uuid4()), "event_type": "product_view",
                                           "product_id": pid, "dwell_ms": random.randint(500, 20000)}]})

    @task(2)
    def home(self):
        self.client.get("/api/v1/recommendations/popular", params={"limit": 8}, name="GET /recommendations/popular")
        self.client.get("/api/v1/recommendations/home", params={"limit": 8}, name="GET /recommendations/home (guest)")
        self.client.get("/api/v1/categories", name="GET /categories")


class Buyer(HttpUser):
    weight = 2
    wait_time = between(1, 3)

    def on_start(self):
        email = f"load.{uuid.uuid4().hex[:12]}@loadtest.local"
        r = self.client.post("/api/v1/users", name="POST /users",
                             json={"email": email, "password": "Matkhau123", "full_name": "Load Test"})
        self.headers = {"Authorization": f"Bearer {r.json()['access_token']}"} if r.ok else {}
        self.session = str(uuid.uuid4())

    @task(3)
    def personalised_home(self):
        params = {"limit": 12}
        budget = random.choice(BUDGETS)
        if budget:
            params["max_price"] = budget
        self.client.get("/api/v1/recommendations/home", params=params, name="GET /recommendations/home (buyer)",
                        headers={**self.headers, "X-Session-Id": self.session})

    @task(1)
    def buy(self):
        r = self.client.get("/api/v2/products", params={"q": random.choice(TERMS), "limit": 12},
                            name="GET /api/v2/products?q")
        items = [i for i in r.json().get("items", []) if i["availability"]["in_stock"]] if r.ok else []
        if not items:
            return
        item = random.choice(items)
        add = self.client.post("/api/v1/cart/items", name="POST /cart/items", headers=self.headers,
                               json={"product_id": item["id"], "quantity": 1})
        if not add.ok:
            return
        cart = add.json()
        lines = [{"product_id": line["product_id"], "quantity": line["quantity"],
                  "expected_unit_price": int(line["unit_price_vnd"])}
                 for group in cart["groups"] for line in group["items"]]
        with self.client.post("/api/v1/checkouts", name="POST /checkouts", catch_response=True,
                              headers={**self.headers, "Idempotency-Key": str(uuid.uuid4())},
                              json={"items": lines, "shipping": {"name": "Load", "phone": "0912345678",
                                                                 "address": "144 Xuân Thủy, Hà Nội"}}) as res:
            # 409 do hết hàng/đổi giá khi nhiều người mua cùng lúc là kết quả nghiệp vụ hợp lệ, không phải lỗi hệ thống.
            if res.status_code == 409:
                res.success()
                for line in lines:
                    self.client.delete(f"/api/v1/cart/items/{line['product_id']}", name="DELETE /cart/items/{id}",
                                       headers=self.headers)

    @task(1)
    def orders(self):
        self.client.get("/api/v1/orders", params={"limit": 10}, name="GET /orders", headers=self.headers)
