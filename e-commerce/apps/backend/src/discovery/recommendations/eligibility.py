"""Bộ lọc điều kiện chung cho MỌI danh sách gợi ý (SPEC-09), áp ngay trước khi trả về.

Sản phẩm hợp lệ: đang bán (status active), còn hàng (tồn kho > 0) và giá hiện tại <= ngân sách nếu có.
Thiếu sản phẩm hợp lệ thì trả danh sách ngắn hơn (hoặc rỗng), không bù hàng không hợp lệ.
"""
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from catalog.model import Product
from orders.model import Inventory


def eligible_ids(s: Session, product_ids: list[uuid.UUID], max_price: int | None) -> set[uuid.UUID]:
    if not product_ids:
        return set()
    q = (
        select(Product.id)
        .join(Inventory, Inventory.product_id == Product.id)
        .where(Product.id.in_(product_ids), Product.status == "active", Inventory.quantity > 0)
    )
    if max_price is not None:
        q = q.where(Product.price <= max_price)
    return set(s.scalars(q))


def keep_eligible(s: Session, ranked: list, max_price: int | None) -> list:
    """Giữ nguyên thứ tự, bỏ phần tử không hợp lệ và phần tử trùng sản phẩm."""
    ok = eligible_ids(s, [r.product_id for r in ranked], max_price)
    seen, out = set(), []
    for r in ranked:
        if r.product_id in ok and r.product_id not in seen:
            seen.add(r.product_id)
            out.append(r)
    return out
