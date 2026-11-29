"""Endpoint Catalog (/api/v1): tỉnh/thành, gian hàng và sản phẩm của seller."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from accounts.authentication import CurrentAuth
from accounts.permissions import require_role
from catalog import admin_categories, categories, inventory, listings, repository, shops, storefront
from catalog.schema import (
    AdminCategoryOut, CategoryCreateRequest, CategoryUpdateRequest, InventoryOut, InventoryUpdateRequest,
    CatalogCategoryGroup, CatalogProductDetail, CatalogProductPage, CatalogSort, CategorySlug,
    CreateShopRequest, ProductCategoryOut, ProductInput, ProductState, ProductStatusRequest, ProvinceOut, SellerProductOut,
    SellerProductPage, ShopOut,
)
from common.versioning import mark_deprecated
from db import session_scope

router = APIRouter(prefix="/api/v1")
SellerAuth = Annotated[CurrentAuth, Depends(require_role("seller"))]
AdminAuth = Annotated[CurrentAuth, Depends(require_role("admin"))]


@router.get("/provinces", response_model=list[ProvinceOut])
def list_provinces():
    with session_scope() as s:
        return [ProvinceOut.model_validate(p) for p in repository.list_provinces(s)]


@router.get("/categories", response_model=list[CatalogCategoryGroup])
def list_categories():
    with session_scope() as s:
        return categories.category_tree(s)


@router.get("/products", response_model=CatalogProductPage)
def browse_products(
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
    mark_deprecated(response, "/api/v1/products", "/api/v2/products")
    with session_scope() as s:
        return storefront.list_products(
            s, q=q, category=category, min_price=min_price, max_price=max_price,
            brand=brand, province_code=province_code, page=page, limit=limit, sort=sort,
        )


@router.get("/products/{product_id}", response_model=CatalogProductDetail)
def get_product(product_id: uuid.UUID, response: Response):
    response.headers["Cache-Control"] = "no-store"
    mark_deprecated(response, "/api/v1/products/{product_id}", f"/api/v2/products/{product_id}")
    with session_scope() as s:
        return storefront.product_detail(s, product_id)


@router.get("/shops/me", response_model=ShopOut)
def get_my_shop(response: Response, auth: SellerAuth):
    with session_scope() as s:
        out = ShopOut.model_validate(shops.my_shop(s, auth.user.id))
    response.headers["Cache-Control"] = "no-store"
    return out


@router.put("/shops/me", response_model=ShopOut)
def update_my_shop(body: CreateShopRequest, response: Response, auth: SellerAuth):
    response.headers["Cache-Control"] = "no-store"
    with session_scope() as s:
        shop = shops.update_my_shop(s, auth.user.id, name=body.name, province_code=body.province_code)
        return ShopOut.model_validate(shop)


@router.get("/shops/me/product-categories", response_model=list[ProductCategoryOut])
def list_product_categories(response: Response, auth: SellerAuth):
    response.headers["Cache-Control"] = "no-store"
    with session_scope() as s:
        shops.my_shop(s, auth.user.id)
        return categories.product_categories(s)


@router.get("/shops/me/products", response_model=SellerProductPage)
def list_my_products(
    response: Response, auth: SellerAuth, q: str = Query("", max_length=255, pattern=r"^[^\x00]*$"),
    status: ProductState | None = None, page: int = Query(1, ge=1, le=100_000), limit: int = Query(12, ge=1, le=50),
):
    response.headers["Cache-Control"] = "no-store"
    with session_scope() as s:
        return listings.list_products(s, shops.my_shop(s, auth.user.id).id, q=q, status=status, page=page, limit=limit)


@router.post("/shops/me/products", status_code=201, response_model=SellerProductOut)
def create_my_product(body: ProductInput, response: Response, auth: SellerAuth):
    response.headers["Cache-Control"] = "no-store"
    with session_scope() as s:
        return listings.create_product(s, shops.my_shop(s, auth.user.id).id, body)


@router.put("/shops/me/products/{product_id}", response_model=SellerProductOut)
def update_my_product(product_id: uuid.UUID, body: ProductInput, response: Response, auth: SellerAuth):
    response.headers["Cache-Control"] = "no-store"
    with session_scope() as s:
        return listings.update_product(s, shops.my_shop(s, auth.user.id).id, product_id, body)


@router.patch("/shops/me/products/{product_id}/status", response_model=SellerProductOut)
def change_my_product_status(product_id: uuid.UUID, body: ProductStatusRequest, response: Response, auth: SellerAuth):
    response.headers["Cache-Control"] = "no-store"
    with session_scope() as s:
        return listings.set_product_status(s, shops.my_shop(s, auth.user.id).id, product_id, body.status)


@router.get("/admin/categories", response_model=list[AdminCategoryOut])
def admin_list_categories(_: AdminAuth):
    with session_scope() as s:
        return admin_categories.list_categories(s)


@router.post("/admin/categories", response_model=AdminCategoryOut, status_code=201)
def admin_create_category(body: CategoryCreateRequest, response: Response, auth: AdminAuth):
    with session_scope() as s:
        out = admin_categories.create(s, auth.user.id, body)
    response.headers["Location"] = f"/api/v1/admin/categories/{out.id}"
    return out


@router.patch("/admin/categories/{category_id}", response_model=AdminCategoryOut)
def admin_update_category(category_id: uuid.UUID, body: CategoryUpdateRequest, auth: AdminAuth):
    with session_scope() as s:
        return admin_categories.update(s, auth.user.id, category_id, body)


@router.delete("/admin/categories/{category_id}", status_code=204)
def admin_delete_category(category_id: uuid.UUID, auth: AdminAuth):
    with session_scope() as s:
        admin_categories.delete(s, auth.user.id, category_id)
    return Response(status_code=204)


@router.get("/products/{product_id}/inventory", response_model=InventoryOut)
def get_inventory(product_id: uuid.UUID, auth: SellerAuth):
    with session_scope() as s:
        shop = shops.my_shop(s, auth.user.id)
        return InventoryOut.model_validate(inventory.owned_stock(s, shop.id, product_id))


@router.put("/products/{product_id}/inventory", response_model=InventoryOut)
def put_inventory(product_id: uuid.UUID, body: InventoryUpdateRequest, auth: SellerAuth):
    with session_scope() as s:
        shop = shops.my_shop(s, auth.user.id)
        inventory.owned_stock(s, shop.id, product_id, lock=True)
        inventory.put_quantity(s, product_id, body.quantity)
        s.flush()
        s.expire_all()
        return InventoryOut.model_validate(inventory.owned_stock(s, shop.id, product_id))
