from typing import Annotated, Literal

from fastapi import APIRouter, Path
from pydantic import AfterValidator

from backend.commerce.accounts.authentication import ADMIN, SESSION, USER
from backend.commerce.orders.schemas import validate_bigint

from . import service
from .schemas import SellerApplicationCreate, SellerApplicationList, SellerApplicationOut, SellerApplicationReject

Identifier = Annotated[str, Path(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]

user_router = APIRouter(prefix="/api/v1/seller-applications", tags=["Seller applications"])
admin_router = APIRouter(prefix="/api/v1/admin/seller-applications", tags=["Seller applications"])


@user_router.get("/me", operation_id="listMySellerApplications")
def list_mine(user: USER, session: SESSION) -> SellerApplicationList:
    return service.list_mine(session, user)


@user_router.post("", status_code=201, operation_id="submitSellerApplication")
def apply(body: SellerApplicationCreate, user: USER, session: SESSION) -> SellerApplicationOut:
    return service.apply(session, user, body)


@admin_router.get("", operation_id="adminListSellerApplications")
def list_admin(admin: ADMIN, session: SESSION,
               status: Literal["pending", "approved", "rejected"] | None = "pending") -> SellerApplicationList:
    return service.list_admin(session, status)


@admin_router.post("/{application_id}/approve", operation_id="adminApproveSellerApplication")
def approve(application_id: Identifier, admin: ADMIN, session: SESSION) -> SellerApplicationOut:
    return service.approve(session, admin, int(application_id))


@admin_router.post("/{application_id}/reject", operation_id="adminRejectSellerApplication")
def reject(application_id: Identifier, body: SellerApplicationReject,
           admin: ADMIN, session: SESSION) -> SellerApplicationOut:
    return service.reject(session, admin, int(application_id), body.reason)
