"""Catalog API v2 (/api/v2) — thay đổi phá vỡ tương thích so với v1, xem docs/API_Lifecycle.md.

1. Giá là đối tượng Money `{amount, currency}` thay vì số nguyên trần (chuẩn bị cho đa tiền tệ).
2. Danh sách trả `{items, page, next_page}` thay cho `has_more` (client không phải tự cộng trang).
3. Chi tiết sản phẩm gom tình trạng hàng vào `availability: {in_stock, quantity}`.
Logic nghiệp vụ dùng chung storefront của v1; v2 chỉ là lớp biểu diễn khác.
"""
import uuid

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel

from catalog import storefront
from catalog.schema import CatalogCategory, CatalogShop, CatalogSort, CategorySlug
from db import session_scope
from reviews.schema import ProductReviewSummary

router = APIRouter(prefix="/api/v2")


class Money(BaseModel):
    amount: int
    currency: str = "VND"


class Availability(BaseModel):
    in_stock: bool
    quantity: int | None = None


class ProductCardV2(BaseModel):
    id: uuid.UUID
    name: str
    brand: str | None
    price: Money
    availability: Availability
    shop: CatalogShop
    image_url: str | None


class ProductPageV2(BaseModel):
    items: list[ProductCardV2]
    page: int
    next_page: int | None


class ProductDetailV2(BaseModel):
    id: uuid.UUID
    name: str
    brand: str | None
    description: str | None
    price: Money
    availability: Availability
    shop: CatalogShop
    images: list[str]
    category: CatalogCategory
    parent_category: CatalogCategory | None
    reviews: ProductReviewSummary


@router.get("/products", response_model=ProductPageV2)
def browse_products_v2(
    response: Response,
    q: str = Query("", max_length=255, pattern=r"^[^\x00]*$"),
    category: list[CategorySlug] | None = Query(None),
    min_price: int | None = Query(None, ge=0, le=9_007_199_254_740_991),
    max_price: int | None = Query(None, ge=0, le=9_007_199_254_740_991),
    brand: str | None = Query(None, max_length=100, pattern=r"^[^\x00]*$"),
    province_code: str | None = Query(None, min_length=1, max_length=4, pattern=r"^[^\x00]+$"),
    sort: CatalogSort | None = Query(None),
    page: int = Query(1, ge=1, le=100_000),
    limit: int = Query(12, ge=1, le=50),
):
    response.headers["Cache-Control"] = "no-store"
    with session_scope() as s:
        v1 = storefront.list_products(
            s, q=q, category=category, min_price=min_price, max_price=max_price,
            brand=brand, province_code=province_code, page=page, limit=limit, sort=sort,
        )
    return ProductPageV2(
        items=[ProductCardV2(id=i.id, name=i.name, brand=i.brand, price=Money(amount=i.price),
                             availability=Availability(in_stock=i.in_stock), shop=i.shop, image_url=i.image_url)
               for i in v1.items],
        page=page, next_page=page + 1 if v1.has_more else None,
    )


@router.get("/products/{product_id}", response_model=ProductDetailV2)
def get_product_v2(product_id: uuid.UUID, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with session_scope() as s:
        d = storefront.product_detail(s, product_id)
    return ProductDetailV2(
        id=d.id, name=d.name, brand=d.brand, description=d.description, price=Money(amount=d.price),
        availability=Availability(in_stock=d.in_stock, quantity=d.available_quantity), shop=d.shop,
        images=d.images, category=d.category, parent_category=d.parent_category, reviews=d.reviews,
    )
