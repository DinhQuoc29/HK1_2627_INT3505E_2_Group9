"""Nạp sản phẩm thật (bộ dữ liệu Tiki công khai) vào DB local: nhà bán, shop, sản phẩm, ảnh, tồn kho.

    cd apps/backend
    .venv/bin/python scripts/seed_catalog.py            # Windows: .venv\\Scripts\\python scripts\\seed_catalog.py

Lần đầu script tự tải 3 file CSV về apps/backend/seed_data/tiki/ (không commit thư mục này).
Chạy lại nhiều lần vẫn an toàn: id sinh cố định từ id Tiki, bản ghi đã có thì bỏ qua.

Chỉ nạp danh mục sản phẩm. Hoạt động (lượt xem, giỏ, đơn, đánh giá) do simulate_activity.py sinh sau,
nên rating_avg/rating_count để 0 và được tính lại từ đánh giá giả lập, không chép điểm của Tiki.

Tài khoản nhà bán: seller.tiki<seller_id>@example.com, mật khẩu chung SELLER_PASSWORD (chỉ để demo).
"""
import argparse
import collections
import random
import re
from datetime import datetime, timedelta, timezone

import seed_common as sc  # noqa: E402  (seed_common thêm src/ vào sys.path)

from catalog.text import normalize_name  # noqa: E402
from sqlalchemy import text  # noqa: E402

SELLER_PASSWORD = "Seller12345"
EMAIL_TEMPLATE = "seller.tiki{}@example.com"
NO_BRAND = {"", "oem", "khong ro", "no brand", "khong thuong hieu", "none", "nan"}
TIKI_TRADING_ID = "1"

INACTIVE_RATE = 0.02      # sản phẩm shop đã tạm ẩn
OUT_OF_STOCK_RATE = 0.04  # tồn kho 0
NEW_RATE = 0.04           # đăng trong 7 ngày gần nhất (kiểm thử "sản phẩm mới" của Popular)
HISTORY_DAYS = 180
# Bộ dữ liệu gốc lấy nhiều từ mục đồ lót (~21% quần áo): chỉ giữ các món bán chạy nhất cho cân đối.
UNDERWEAR_CAP = 30
UNDERWEAR = re.compile(r"\blot\b|nang nguc|bralette|corset")


def _rng(*key) -> random.Random:
    """Bộ sinh ngẫu nhiên riêng cho từng bản ghi: kết quả không phụ thuộc thứ tự dòng."""
    return random.Random(sc.seed_uuid("rng", ":".join(map(str, key))).int)


def _int(value, default=0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _clean_brand(name: str) -> str | None:
    name = (name or "").strip()
    return None if sc.fold(name) in NO_BRAND else name[:100]


def _description(row: dict, brand: str | None) -> str:
    desc = (row.get("short_description") or "").strip()
    if desc:
        return desc
    parts = [row["name"].strip() + "."]
    if brand:
        parts.append(f"Thương hiệu: {brand}.")
    if (row.get("origin") or "").strip():
        parts.append(f"Xuất xứ: {row['origin'].strip()}.")
    if (row.get("warranty_info") or "").strip():
        parts.append(f"Bảo hành: {row['warranty_info'].strip()}.")
    if row.get("is_authentic") == "True":
        parts.append("Cam kết hàng chính hãng.")
    return " ".join(parts)


def _province(seller_id: str) -> str:
    if seller_id == TIKI_TRADING_ID:
        return "79"
    codes, weights = zip(*sc.PROVINCE_WEIGHTS.items())
    return _rng("province", seller_id).choices(codes, weights)[0]


def _stock(tiki_id: str, sold: int) -> int:
    r = _rng("stock", tiki_id)
    if r.random() < OUT_OF_STOCK_RATE:
        return 0
    base = 20 + min(sold, 5000) // 10       # bán chạy thì nhập nhiều hơn
    return int(base * r.uniform(0.5, 2.0))


def _created_at(tiki_id: str, now: datetime) -> datetime:
    r = _rng("created", tiki_id)
    days = r.uniform(0, 7) if r.random() < NEW_RATE else r.uniform(7, HISTORY_DAYS)
    return now - timedelta(days=days)


def is_underwear(row: dict) -> bool:
    return sc.map_category(row["category_name"]) == "quan-ao" and bool(UNDERWEAR.search(sc.fold(row["category_name"])))


def underwear_to_keep(rows: list[dict]) -> set[str]:
    """UNDERWEAR_CAP món đồ lót bán chạy nhất (theo quantity_sold của Tiki), id Tiki."""
    items = sorted((r for r in rows if is_underwear(r)), key=lambda r: (-_int(r["quantity_sold"]), r["product_id"]))
    return {r["product_id"] for r in items[:UNDERWEAR_CAP]}


def build(rows: list[dict], sellers: dict[str, dict], now: datetime):
    """Chuyển dòng CSV thành bản ghi DB (chưa ghi). Trả về (users, shops, products, images, stocks, stats)."""
    stats = collections.Counter()
    products, images, stocks = [], [], []
    used_sellers: dict[str, str] = {}
    keep_underwear = underwear_to_keep(rows)

    for row in rows:
        slug = sc.map_category(row["category_name"])
        price = _int(row["price"])
        name = row["name"].strip()[:255]
        if slug is None:
            stats["skip_category"] += 1
            continue
        if is_underwear(row) and row["product_id"] not in keep_underwear:
            stats["skip_underwear"] += 1
            continue
        if price <= 0 or not name:
            stats["skip_invalid"] += 1
            continue
        tiki_id, seller_id = row["product_id"], row["seller_id"] or "unknown"
        used_sellers.setdefault(seller_id, row["seller_name"] or f"Nhà bán {seller_id}")
        brand = _clean_brand(row["brand_name"])
        pid = sc.seed_uuid("product", tiki_id)
        created = _created_at(tiki_id, now)
        status = "inactive" if _rng("status", tiki_id).random() < INACTIVE_RATE else "active"
        products.append(dict(
            id=pid, shop_id=sc.seed_uuid("shop", seller_id), slug=slug, brand=brand, name=name,
            name_normalized=normalize_name(name)[:255], description=_description(row, brand),
            price=price, status=status, created_at=created,
        ))
        if (row.get("thumbnail_url") or "").startswith("http"):
            images.append(dict(id=sc.seed_uuid("image", tiki_id), product_id=pid,
                               url=row["thumbnail_url"][:500], created_at=created))
        stocks.append(dict(product_id=pid, quantity=_stock(tiki_id, _int(row["quantity_sold"])),
                           updated_at=created))
        stats[slug] += 1

    users, shops = [], []
    for seller_id, fallback_name in used_sellers.items():
        name = (sellers.get(seller_id, {}).get("seller_name") or fallback_name).strip()
        uid = sc.seed_uuid("seller_user", seller_id)
        joined = now - timedelta(days=HISTORY_DAYS + _rng("joined", seller_id).uniform(1, 365))
        users.append(dict(id=uid, email=EMAIL_TEMPLATE.format(seller_id).lower(), full_name=name[:100],
                          created_at=joined))
        shops.append(dict(id=sc.seed_uuid("shop", seller_id), owner_user_id=uid, name=name[:150],
                          province_code=_province(seller_id), created_at=joined))
    return users, shops, products, images, stocks, stats


def write(conn, users, shops, products, images, stocks) -> dict:
    from accounts.authentication import hash_password
    password_hash = hash_password(SELLER_PASSWORD)      # băm 1 lần, dùng chung cho mọi nhà bán
    categories = dict(conn.execute(text("SELECT slug, id FROM categories WHERE level = 2")).all())
    missing = {p["slug"] for p in products} - categories.keys()
    if missing:
        raise SystemExit(f"Thiếu danh mục {sorted(missing)}: hãy chạy migration 005 trước.")

    def run(sql, params) -> int:
        if not params:
            return 0
        return conn.execute(text(sql), params).rowcount

    inserted = {}
    inserted["users"] = run(
        """INSERT INTO users (id, email, password_hash, full_name, role, status, email_verified_at,
                              created_at, updated_at)
           VALUES (:id, :email, :pw, :full_name, 'seller', 'active', :created_at, :created_at, :created_at)
           ON CONFLICT DO NOTHING""",
        [dict(u, pw=password_hash) for u in users])
    run("""INSERT INTO privacy_settings (user_id, personalization_enabled, updated_at)
           VALUES (:id, TRUE, :created_at) ON CONFLICT DO NOTHING""", users)
    inserted["shops"] = run(
        """INSERT INTO shops (id, owner_user_id, name, province_code, created_at, updated_at)
           VALUES (:id, :owner_user_id, :name, :province_code, :created_at, :created_at)
           ON CONFLICT DO NOTHING""", shops)
    inserted["products"] = run(
        """INSERT INTO products (id, shop_id, category_id, brand, name, name_normalized, description, price,
                                 status, rating_avg, rating_count, created_at, updated_at)
           VALUES (:id, :shop_id, :category_id, :brand, :name, :name_normalized, :description, :price,
                   :status, 0, 0, :created_at, :created_at)
           ON CONFLICT DO NOTHING""",
        [dict(p, category_id=categories[p["slug"]]) for p in products])
    inserted["product_images"] = run(
        """INSERT INTO product_images (id, product_id, url, position, created_at)
           VALUES (:id, :product_id, :url, 0, :created_at) ON CONFLICT DO NOTHING""", images)
    inserted["inventories"] = run(
        """INSERT INTO inventories (product_id, quantity, updated_at)
           VALUES (:product_id, :quantity, :updated_at) ON CONFLICT DO NOTHING""", stocks)
    return inserted


def prune(conn, rows: list[dict], kept: set) -> tuple[int, int]:
    """Gỡ sản phẩm seed từ lần chạy trước nhưng nay không còn được chọn (vd. đồ lót vượt UNDERWEAR_CAP).
    Chưa có đơn/đánh giá thì xóa hẳn; đã có (vd. đơn bạn tự đặt trên web) thì chỉ ẩn để giữ lịch sử đơn."""
    stale = [sc.seed_uuid("product", r["product_id"]) for r in rows]
    stale = [pid for pid in stale if pid not in kept]
    if not stale:
        return 0, 0
    params = {"ids": stale}
    deleted = conn.execute(text("""
        DELETE FROM products p WHERE p.id = ANY(:ids)
           AND NOT EXISTS (SELECT 1 FROM order_items oi WHERE oi.product_id = p.id)
           AND NOT EXISTS (SELECT 1 FROM reviews r WHERE r.product_id = p.id)"""), params).rowcount
    hidden = conn.execute(text("""
        UPDATE products SET status = 'inactive', updated_at = now()
         WHERE id = ANY(:ids) AND status <> 'inactive'"""), params).rowcount
    conn.execute(text("DELETE FROM product_popularity WHERE product_id = ANY(:ids)"), params)
    return deleted, hidden


def main() -> None:
    sc.utf8_console()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--redownload", action="store_true", help="tải lại CSV dù đã có")
    parser.add_argument("--dry-run", action="store_true", help="chỉ in thống kê, không ghi DB")
    parser.add_argument("--prune", action="store_true",
                        help="gỡ sản phẩm seed cũ không còn được chọn (chạy simulate_activity.py --clear trước)")
    args = parser.parse_args()

    sc.require_local_db()
    sc.ensure_dataset(force=args.redownload)
    rows = sc.read_csv("products.csv")
    sellers = {s["seller_id"]: s for s in sc.read_csv("sellers.csv")}
    now = datetime.now(timezone.utc)

    users, shops, products, images, stocks, stats = build(rows, sellers, now)
    print(f"Đọc {len(rows)} sản phẩm Tiki -> giữ {len(products)} (bỏ {stats['skip_category']} ngoài 12 danh mục, "
          f"{stats['skip_invalid']} thiếu giá/tên, {stats['skip_underwear']} đồ lót vượt mức {UNDERWEAR_CAP}); "
          f"{len(shops)} shop.")
    for slug, n in sorted(((k, v) for k, v in stats.items() if not k.startswith("skip")), key=lambda x: -x[1]):
        print(f"  {slug:<26}{n:>5}")
    if args.dry_run:
        return

    from db import engine
    with engine.begin() as conn:                        # một transaction: lỗi giữa chừng thì không ghi gì
        inserted = write(conn, users, shops, products, images, stocks)
        if args.prune:
            deleted, hidden = prune(conn, rows, {p["id"] for p in products})
            print(f"Đã gỡ sản phẩm không còn chọn: xóa {deleted}, ẩn {hidden} (có đơn/đánh giá nên giữ lại).")
    print("Đã ghi mới: " + ", ".join(f"{k}={v}" for k, v in inserted.items())
          + "  (0 nghĩa là đã có từ lần chạy trước)")
    print(f"Đăng nhập shop bất kỳ: {EMAIL_TEMPLATE.format(TIKI_TRADING_ID)} / {SELLER_PASSWORD}")


if __name__ == "__main__":
    main()
