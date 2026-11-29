"""Ghi số lượng tồn kho tuyệt đối khi người bán cập nhật sản phẩm."""
import uuid

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from orders.model import Inventory


def put_quantity(s: Session, product_id: uuid.UUID, quantity: int) -> None:
    stmt = insert(Inventory).values(product_id=product_id, quantity=quantity)
    s.execute(stmt.on_conflict_do_update(
        index_elements=[Inventory.product_id],
        set_={"quantity": stmt.excluded.quantity, "updated_at": func.now()},
        where=Inventory.quantity != stmt.excluded.quantity,
    ))


def owned_stock(s: Session, shop_id: uuid.UUID, product_id: uuid.UUID, *, lock: bool = False):
    """Tồn kho của sản phẩm thuộc shop của seller. 404 nếu không có sản phẩm, 403 nếu của shop khác."""
    from sqlalchemy import select

    from catalog.model import Product
    from common.errors import ProblemError

    stmt = select(Product.shop_id).where(Product.id == product_id)
    owner = s.scalar(stmt.with_for_update() if lock else stmt)
    if owner is None:
        raise ProblemError(404, "product-not-found", "Không tìm thấy sản phẩm.")
    if owner != shop_id:
        raise ProblemError(403, "forbidden", "Sản phẩm không thuộc gian hàng của bạn.")
    stock = s.get(Inventory, product_id, with_for_update=lock)
    if stock is None:
        put_quantity(s, product_id, 0)
        s.flush()
        stock = s.get(Inventory, product_id)
    return stock
