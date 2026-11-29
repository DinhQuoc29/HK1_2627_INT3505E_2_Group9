# Kiểm thử tải (Locust)

Kịch bản trong [`locustfile.py`](locustfile.py): 80% người xem (tìm kiếm, chi tiết, sản phẩm tương tự, Phổ biến, sự
kiện) và 20% người mua (đăng ký, gợi ý cá nhân hóa, thêm giỏ, checkout có Idempotency-Key, xem đơn).
Kết quả và phân tích: [docs/Performance_Report.md](../docs/Performance_Report.md). Số liệu gốc: `results/*.csv`, báo cáo
HTML: `results/*.html`.

```bash
# 1. Backend riêng để đo: 4 worker, tắt rate limit (nếu không mọi request từ một IP sẽ bị 429)
cd apps/backend/src
API_RATE_LIMIT_PER_MINUTE=0 RATE_LIMIT_PER_MINUTE=0 EVENTS_RATE_LIMIT_PER_MINUTE=0 \
  ../.venv/bin/uvicorn app:create_app --factory --port 5001 --workers 4 --no-access-log

# 2. Locust (venv riêng: python -m venv .venv-perf && .venv-perf/bin/pip install locust)
cd e-commerce
locust -f perf/locustfile.py --host http://localhost:5001 --headless -u 200 -r 20 -t 90s \
  --csv perf/results/run --html perf/results/run.html

# 3. Dọn tài khoản/đơn do Locust tạo (hoàn lại tồn kho)
docker exec -i ecommerce-db psql -U ecommerce -d ecommerce < perf/cleanup.sql
```
