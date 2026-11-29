"""Tài khoản demo cho 3 vai trò + một shop có hàng (chạy lại nhiều lần vẫn an toàn, chỉ DB local).

    cd apps/backend
    .venv/bin/python scripts/seed_demo_accounts.py

| Vai trò | Email           | Mật khẩu |
| admin   | admin@test.com  | 123456   |
| seller  | seller@test.com | 123456   |
| buyer   | buyer@test.com  | 123456   |

Mật khẩu đơn giản chỉ để demo: được ghi thẳng vào DB (API đăng ký/đổi mật khẩu vẫn áp quy tắc mạnh).
Shop "Test Shop" (Hà Nội) có 3 sản phẩm, tồn kho được đặt lại về 100 mỗi lần chạy để demo checkout lặp lại.
Postman collection (docs/postman) dùng các tài khoản này.
"""
import pathlib
import sys
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from sqlalchemy import text  # noqa: E402

import seed_common as sc  # noqa: E402
from accounts.authentication import hash_password  # noqa: E402
from catalog.text import normalize_name  # noqa: E402
from db import engine  # noqa: E402

PASSWORD = "123456"
NS = uuid.UUID("2f0a4f1e-5c1b-4f7a-9a51-6d2b8e7c9d10")
ACCOUNTS = [("admin@test.com", "Quản trị Demo", "admin"),
            ("seller@test.com", "Người bán Demo", "seller"),
            ("buyer@test.com", "Người mua Demo", "buyer")]
PRODUCTS = [
    ("Bình giữ nhiệt Test Shop 500ml", "Lock&Lock", "do-dung-nha-bep", 189_000),
    ("Tai nghe Test Shop Bluetooth", "Sony", "thiet-bi-am-thanh", 590_000),
    ("Sổ tay Test Shop A5", None, "van-phong-pham", 45_000),
]


def main() -> None:
    sc.require_local_db()
    hashed = hash_password(PASSWORD)
    with engine.begin() as c:
        ids = {}
        for email, name, role in ACCOUNTS:
            uid = uuid.uuid5(NS, email)
            ids[role] = c.execute(text("""
                INSERT INTO users (id, email, password_hash, full_name, role, status, email_verified_at)
                VALUES (:id, :e, :h, :n, :r, 'active', now())
                ON CONFLICT (email) DO UPDATE SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role,
                    status = 'active', email_verified_at = COALESCE(users.email_verified_at, now()),
                    failed_login_count = 0, locked_until = NULL
                RETURNING id"""), {"id": uid, "e": email, "h": hashed, "n": name, "r": role}).scalar()
        shop = c.execute(text("SELECT id FROM shops WHERE owner_user_id = :u"), {"u": ids["seller"]}).scalar()
        if shop is None:
            shop = uuid.uuid5(NS, "shop")
            c.execute(text("INSERT INTO shops (id, owner_user_id, name, province_code) VALUES (:s, :u, 'Test Shop', '01')"),
                      {"s": shop, "u": ids["seller"]})
        for name, brand, slug, price in PRODUCTS:
            pid = uuid.uuid5(NS, name)
            category = c.execute(text("SELECT id FROM categories WHERE slug = :s"), {"s": slug}).scalar()
            c.execute(text("""
                INSERT INTO products (id, shop_id, category_id, name, name_normalized, brand, description, price)
                VALUES (:id, :shop, :cat, :name, :norm, :brand, :desc, :price)
                ON CONFLICT (id) DO UPDATE SET status = 'active', price = EXCLUDED.price"""),
                {"id": pid, "shop": shop, "cat": category, "name": name, "norm": normalize_name(name), "brand": brand,
                 "desc": f"Sản phẩm demo của Test Shop: {name}.", "price": price})
            # Ảnh: mượn ảnh thật của một sản phẩm cùng danh mục (nếu catalog đã được seed).
            image = c.execute(text("""SELECT pi.url FROM product_images pi JOIN products p ON p.id = pi.product_id
                                      WHERE p.category_id = :cat AND p.id <> :id ORDER BY p.id LIMIT 1"""),
                              {"cat": category, "id": pid}).scalar()
            c.execute(text("DELETE FROM product_images WHERE product_id = :p"), {"p": pid})
            if image:
                c.execute(text("INSERT INTO product_images (id, product_id, url, position) VALUES (:i, :p, :u, 0)"),
                          {"i": uuid.uuid5(NS, "img:" + name), "p": pid, "u": image})
            c.execute(text("""INSERT INTO inventories (product_id, quantity) VALUES (:p, 100)
                              ON CONFLICT (product_id) DO UPDATE SET quantity = 100, updated_at = now()"""), {"p": pid})
    for email, _, role in ACCOUNTS:
        print(f"  {role:<6} {email:<16} / {PASSWORD}")
    print("Shop 'Test Shop' có 3 sản phẩm, tồn kho 100.")


if __name__ == "__main__":
    main()
