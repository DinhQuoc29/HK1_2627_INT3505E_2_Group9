import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

# Test phải độc lập với .env của từng máy: biến môi trường thật được ưu tiên hơn .env (dotenv không ghi đè).
for _key, _value in {
    "GOOGLE_CLIENT_ID": "", "FACEBOOK_APP_ID": "", "FACEBOOK_APP_SECRET": "",
    "RATE_LIMIT_PER_MINUTE": "20", "LOGIN_MAX_FAILURES": "5",
    "API_RATE_LIMIT_PER_MINUTE": "0", "METRICS_TOKEN": "", "CORS_ORIGINS": "",
}.items():
    os.environ[_key] = _value

import pytest
from dotenv import find_dotenv, load_dotenv

# Test chạy trên database riêng (mặc định <tên DB dev>_test) để không đụng dữ liệu demo.
# Đặt TEST_DATABASE_URL để chọn DB khác (CI dùng biến này). DB được tạo và migrate tự động.
load_dotenv(find_dotenv())
if not os.getenv("TEST_DATABASE_URL"):
    _dev = os.getenv("DATABASE_URL", "postgresql+psycopg://ecommerce:ecommerce@localhost:5432/ecommerce")
    _base, _, _name = _dev.rpartition("/")
    os.environ["TEST_DATABASE_URL"] = f"{_base}/{_name.split('?')[0]}_test"
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import migrate  # noqa: E402

migrate.migrate(os.environ["DATABASE_URL"], create_db=True, quiet=True)

from db import SessionLocal  # noqa: E402

# Import toàn bộ entity để metadata đầy đủ.
import accounts.model  # noqa: F401
import cart.model  # noqa: F401
import sellers.model  # noqa: F401
import catalog.model  # noqa: F401
import orders.model  # noqa: F401
import orders.payments.model  # noqa: F401
import reviews.model  # noqa: F401


@pytest.fixture
def session():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.rollback()
        s.close()
