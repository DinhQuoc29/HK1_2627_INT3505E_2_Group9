"""Schema (Pydantic) cho request/response của Catalog (hiện có: Shops, Provinces)."""
import uuid
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from reviews.schema import ProductReviewSummary


class CreateShopRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    province_code: str

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        if not isinstance(v, str) or "\x00" in v:
            raise ValueError("Tên shop không hợp lệ.")
        v = " ".join(v.split())
        if not 3 <= len(v) <= 150:
            raise ValueError("Tên shop từ 3 đến 150 ký tự.")
        return v

    @field_validator("province_code", mode="before")
    @classmethod
    def _province(cls, v):
        if not isinstance(v, str) or "\x00" in v or not 1 <= len(v.strip()) <= 4:
            raise ValueError("Mã tỉnh/thành không hợp lệ.")
        return v.strip()


class ProvinceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str


class ShopOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    province: ProvinceOut
    created_at: datetime


class ProductCategoryOut(BaseModel):
    id: uuid.UUID
    name: str
    parent_name: str


ProductState = Literal["active", "inactive"]
CatalogSort = Literal["newest", "price-asc", "price-desc"]
CategorySlug = Annotated[str, StringConstraints(min_length=1, max_length=120, pattern=r"^[^\x00]+$")]
ImageUrl = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class ProductInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=255)
    brand: str | None = Field(default=None, max_length=100)
    description: str = Field(min_length=1, max_length=5000)
    category_id: uuid.UUID
    price: int = Field(strict=True, ge=1, le=9_007_199_254_740_991)
    quantity: int = Field(strict=True, ge=0, le=2_147_483_647)
    images: list[ImageUrl] = Field(min_length=1, max_length=8)

    @field_validator("name", "brand", "description")
    @classmethod
    def _valid_text(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:
            raise ValueError("Không được chứa ký tự rỗng.")
        return value

    @field_validator("images")
    @classmethod
    def _valid_images(cls, images: list[str]) -> list[str]:
        for url in images:
            try:
                parts = urlsplit(url)
                port = parts.port
                valid = (
                    parts.scheme in ("http", "https") and parts.hostname and parts.username is None
                    and parts.password is None and not any(c.isspace() or ord(c) < 32 for c in url)
                    and (port is None or port > 0) and "\\" not in url
                )
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("Link ảnh phải là URL HTTP hoặc HTTPS hợp lệ, không chứa thông tin đăng nhập.")
        return images


class ProductStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: ProductState


class SellerProductOut(BaseModel):
    id: uuid.UUID
    name: str
    brand: str | None
    description: str | None
    category_id: uuid.UUID
    category_name: str
    price: int
    quantity: int
    images: list[str]
    status: ProductState


class SellerProductPage(BaseModel):
    items: list[SellerProductOut]
    has_more: bool


class CatalogCategory(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    slug: str


class CatalogCategoryGroup(CatalogCategory):
    children: list[CatalogCategory]


class CatalogShop(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    province: ProvinceOut


class CatalogProduct(BaseModel):
    id: uuid.UUID
    name: str
    brand: str | None
    price: int
    in_stock: bool
    shop: CatalogShop


class CatalogProductCard(CatalogProduct):
    image_url: str | None


class CatalogProductPage(BaseModel):
    items: list[CatalogProductCard]
    has_more: bool


class CatalogProductDetail(CatalogProduct):
    available_quantity: int
    description: str | None
    images: list[str]
    category: CatalogCategory
    parent_category: CatalogCategory | None
    reviews: ProductReviewSummary


CategoryName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
CategorySlugInput = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120,
                                                     pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]


class CategoryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: CategoryName
    slug: CategorySlugInput | None = None
    parent_id: uuid.UUID | None = None


class CategoryUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: CategoryName | None = None
    parent_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _not_empty(self):
        if not self.model_fields_set:
            raise ValueError("Cần ít nhất một trường name hoặc parent_id.")
        return self


class AdminCategoryOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    level: int
    parent_id: uuid.UUID | None
    product_count: int
    child_count: int
    updated_at: datetime


class InventoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product_id: uuid.UUID
    quantity: int
    updated_at: datetime


class InventoryUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(ge=0, le=1_000_000)
