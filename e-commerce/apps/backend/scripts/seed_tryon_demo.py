"""Seed đầy đủ tài khoản buyer mẫu + 22 sản phẩm Tiki preset cho Phòng phối đồ 2D & Mặc thử AI (an toàn khi chạy lại)."""
from __future__ import annotations

import pathlib
import re
import sys
import unicodedata
import uuid
from urllib.parse import urlparse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

import accounts.model  # noqa: E402,F401
import catalog.model  # noqa: E402,F401
import tryon.model  # noqa: E402,F401
from accounts import authentication, repository as acc_repo  # noqa: E402
from accounts.model import Role, User  # noqa: E402
from catalog.model import Category, Product, ProductImage, ProductStatus, Province, Shop  # noqa: E402
from db import DATABASE_URL, new_id, session_scope  # noqa: E402
from tryon.model import CutoutStatus, ProductCutoutAsset  # noqa: E402

DEV_EMAIL = "demo.buyer@example.com"
DEV_PASSWORD = "Demo12345"
DEV_NAME = "Người Mua Demo"

SELLER_EMAIL = "demo.seller@example.com"
MODAL_BASE = "https://charlotte4306--ecommerce-catvton-worker-catvtonservice-web-app.us-east.modal.run"

# 4 món đã upload PNG tách nền sạch sẵn lên Modal Volume (đọc trực tiếp 0ms khi chạy CatVTON)
MODAL_CUTOUT_TIKI_IDS = {274245353, 150761826, 90024039, 272392288}


def _normalize(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text.lower().replace("đ", "d"))
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _parse_catalog_presets() -> list[dict]:
    ts_path = pathlib.Path(__file__).resolve().parents[2] / "web" / "src" / "buyer" / "outfit-studio" / "catalogPresets.ts"
    raw = ts_path.read_text(encoding="utf-8")
    pattern = re.compile(
        r"id:\s*'([0-9a-f-]+)',\s*"
        r"tikiId:\s*(\d+),\s*"
        r"slot:\s*'([^']+)',\s*"
        r"zone:\s*'([^']+)',\s*"
        r"name:\s*'([^']+)',\s*"
        r"brand:\s*'([^']+)',\s*"
        r"price:\s*([\d_]+),\s*"
        r"colorLabel:\s*'([^']+)',\s*"
        r"imageUrl:\s*'([^']+)'",
        re.MULTILINE,
    )
    items: list[dict] = []
    seen: set[str] = set()
    for m in pattern.finditer(raw):
        pid = m.group(1)
        if pid in seen:
            continue
        seen.add(pid)
        items.append(
            {
                "id": uuid.UUID(pid),
                "tiki_id": int(m.group(2)),
                "slot": m.group(3),
                "name": m.group(5),
                "brand": m.group(6),
                "price": int(m.group(7).replace("_", "")),
                "image_url": m.group(9),
            }
        )
    return items


def main() -> None:
    host = urlparse(DATABASE_URL.replace("postgresql+psycopg", "postgresql")).hostname
    if host not in ("localhost", "127.0.0.1", "::1"):
        sys.exit(f"Từ chối: DATABASE_URL trỏ tới {host!r}, script chỉ dành cho DB local.")

    presets = _parse_catalog_presets()
    assert presets, "Không đọc được danh sách preset từ catalogPresets.ts"

    with session_scope() as s:
        # 1. Buyer demo
        buyer = acc_repo.get_user_by_email(s, DEV_EMAIL)
        if buyer is None:
            buyer = User(
                id=new_id(),
                email=DEV_EMAIL,
                password_hash=authentication.hash_password(DEV_PASSWORD),
                full_name=DEV_NAME,
                role=Role.BUYER.value,
            )
            s.add(buyer)
            s.flush()

        # 2. Seller demo + Shop demo
        seller = acc_repo.get_user_by_email(s, SELLER_EMAIL)
        if seller is None:
            seller = User(
                id=new_id(),
                email=SELLER_EMAIL,
                password_hash=authentication.hash_password(DEV_PASSWORD),
                full_name="Gian Hàng Thời Trang Demo",
                role=Role.SELLER.value,
            )
            s.add(seller)
            s.flush()

        province = s.query(Province).first()
        if province is None:
            province = Province(code="01", name="Thành phố Hà Nội")
            s.add(province)
            s.flush()

        shop = s.query(Shop).filter(Shop.owner_user_id == seller.id).first()
        if shop is None:
            shop = Shop(id=new_id(), owner_user_id=seller.id, name="Tiki Fashion Studio", province_code=province.code)
            s.add(shop)
            s.flush()

        category = s.query(Category).filter(Category.level == 2).first()
        if category is None:
            parent = Category(id=new_id(), parent_id=None, name="Thời trang", slug="thoi-trang", level=1)
            s.add(parent)
            s.flush()
            category = Category(id=new_id(), parent_id=parent.id, name="Thời trang tổng hợp", slug="thoi-trang-tong-hop", level=2)
            s.add(category)
            s.flush()

        # 3. Seed 22 sản phẩm preset + ảnh gốc + cutout_url (nếu đã có trên Modal Volume)
        inserted = 0
        for item in presets:
            prod = s.get(Product, item["id"])
            if prod is None:
                prod = Product(
                    id=item["id"],
                    shop_id=shop.id,
                    category_id=category.id,
                    brand=item["brand"],
                    name=item["name"],
                    name_normalized=_normalize(item["name"]),
                    description=f"Sản phẩm thật từ catalog Tiki (ID {item['tiki_id']})",
                    price=item["price"],
                    status=ProductStatus.ACTIVE.value,
                )
                s.add(prod)
                s.flush()
                s.add(
                    ProductImage(
                        id=new_id(),
                        product_id=prod.id,
                        url=item["image_url"],
                        position=0,
                    )
                )
                inserted += 1

            if item["tiki_id"] in MODAL_CUTOUT_TIKI_IDS:
                cutout_url = f"{MODAL_BASE}/results/cutouts/{item['tiki_id']}.png"
                asset = s.get(ProductCutoutAsset, prod.id)
                if asset is None:
                    s.add(
                        ProductCutoutAsset(
                            product_id=prod.id,
                            source_image_hash=f"tiki-{item['tiki_id']}",
                            cutout_r2_key=f"cutouts/{item['tiki_id']}.png",
                            cutout_url=cutout_url,
                            status=CutoutStatus.READY.value,
                        )
                    )
                else:
                    asset.cutout_url = cutout_url
                    asset.status = CutoutStatus.READY.value

    print(f"Seeded buyer={DEV_EMAIL} + {inserted}/{len(presets)} preset products OK!")


if __name__ == "__main__":
    main()
