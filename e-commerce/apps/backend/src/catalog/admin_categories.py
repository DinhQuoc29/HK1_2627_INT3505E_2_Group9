"""Quản trị cây danh mục 2 cấp (REQ-04, SPEC-04). Chỉ admin.

Quy tắc:
- Danh mục cấp 1 không có cha; cấp 2 có cha là một danh mục cấp 1. Sản phẩm chỉ gắn vào cấp 2.
- Đổi tên/di chuyển giữ nguyên id, nên sản phẩm đang gắn vẫn giữ danh mục (đường dẫn mới hiện ngay).
- Không tạo vòng/độ sâu > 2: danh mục đang có con không thể nhận cha; không thể làm cha của chính mình.
- Danh mục cấp 2 đang có sản phẩm không thể thành cấp 1; chỉ xóa được khi không còn con và sản phẩm.
"""
import logging
import re
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from catalog.model import Category, Product
from catalog.schema import AdminCategoryOut, CategoryCreateRequest, CategoryUpdateRequest
from catalog.text import normalize_name
from common.errors import ProblemError

log = logging.getLogger("app")


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalize_name(name)).strip("-")[:120] or "danh-muc"


def _out(s: Session, c: Category) -> AdminCategoryOut:
    products = s.scalar(select(func.count()).select_from(Product).where(Product.category_id == c.id))
    children = s.scalar(select(func.count()).select_from(Category).where(Category.parent_id == c.id))
    return AdminCategoryOut(id=c.id, name=c.name, slug=c.slug, level=c.level, parent_id=c.parent_id,
                            product_count=products, child_count=children, updated_at=c.updated_at)


def list_categories(s: Session) -> list[AdminCategoryOut]:
    rows = s.scalars(select(Category).order_by(Category.level, Category.name, Category.id)).all()
    return [_out(s, c) for c in rows]


def _get(s: Session, category_id: uuid.UUID, *, lock: bool = False) -> Category:
    stmt = select(Category).where(Category.id == category_id)
    category = s.scalar(stmt.with_for_update() if lock else stmt)
    if category is None:
        raise ProblemError(404, "category-not-found", "Không tìm thấy danh mục.")
    return category


def _parent(s: Session, parent_id: uuid.UUID | None) -> Category | None:
    if parent_id is None:
        return None
    parent = s.get(Category, parent_id)
    if parent is None:
        raise ProblemError(422, "validation-error", "Dữ liệu gửi lên không hợp lệ.",
                           errors=[{"field": "parent_id", "message": "Danh mục cha không tồn tại."}])
    if parent.level != 1:
        raise ProblemError(409, "category-depth", "Danh mục cha phải là danh mục cấp 1 (cây chỉ có 2 cấp).")
    return parent


def _flush(s: Session) -> None:
    try:
        with s.begin_nested():
            s.flush()
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", "") or ""
        if "slug" in constraint:
            raise ProblemError(409, "category-slug-taken", "Slug danh mục đã tồn tại.")
        raise ProblemError(409, "category-name-taken", "Đã có danh mục cùng tên trong cùng danh mục cha.")


def create(s: Session, actor_id: uuid.UUID, body: CategoryCreateRequest) -> AdminCategoryOut:
    parent = _parent(s, body.parent_id)
    category = Category(name=body.name, slug=body.slug or slugify(body.name),
                        parent_id=parent.id if parent else None, level=2 if parent else 1)
    s.add(category)
    _flush(s)
    log.info("admin_category_created actor=%s category_id=%s", actor_id, category.id)
    return _out(s, category)


def update(s: Session, actor_id: uuid.UUID, category_id: uuid.UUID, body: CategoryUpdateRequest) -> AdminCategoryOut:
    category = _get(s, category_id, lock=True)
    if body.name is not None:
        category.name = body.name
    if "parent_id" in body.model_fields_set and body.parent_id != category.parent_id:
        if body.parent_id == category.id:
            raise ProblemError(409, "category-cycle", "Danh mục không thể là cha của chính nó.")
        has_children = s.scalar(select(func.count()).select_from(Category).where(Category.parent_id == category.id))
        parent = _parent(s, body.parent_id)
        if parent is not None and has_children:
            raise ProblemError(409, "category-cycle",
                               "Danh mục đang có danh mục con nên không thể chuyển vào dưới danh mục khác.")
        if parent is None:
            has_products = s.scalar(select(func.count()).select_from(Product).where(Product.category_id == category.id))
            if has_products:
                raise ProblemError(409, "category-has-products",
                                   "Danh mục đang có sản phẩm nên không thể chuyển thành danh mục cấp 1.")
        category.parent_id = parent.id if parent else None
        category.level = 2 if parent else 1
    _flush(s)
    log.info("admin_category_updated actor=%s category_id=%s", actor_id, category.id)
    return _out(s, category)


def delete(s: Session, actor_id: uuid.UUID, category_id: uuid.UUID) -> None:
    category = _get(s, category_id, lock=True)
    out = _out(s, category)
    if out.child_count or out.product_count:
        raise ProblemError(409, "category-in-use", "Chỉ xóa được danh mục không còn danh mục con và sản phẩm.")
    s.delete(category)
    s.flush()
    log.info("admin_category_deleted actor=%s category_id=%s", actor_id, category_id)
