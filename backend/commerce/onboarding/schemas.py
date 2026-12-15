from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.commerce.admin.schemas import Name, Province, Slug

Phone = Annotated[str, Field(pattern=r"^\+?[0-9]{9,15}$", max_length=16)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
Status = Literal["pending", "approved", "rejected"]


class SellerApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shop_name: Name
    shop_slug: Slug
    province_code: Province
    contact_phone: Phone


class SellerApplicationReject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Reason


class SellerApplicationOut(BaseModel):
    id: str
    user_id: str
    applicant_name: str
    applicant_email: str
    shop_name: str
    shop_slug: str
    province_code: str
    contact_phone: str
    status: Status
    created_at: datetime
    reviewed_at: datetime | None
    reviewed_by: str | None
    rejection_reason: str | None
    shop_id: str | None


class SellerApplicationList(BaseModel):
    items: list[SellerApplicationOut]
