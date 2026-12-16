from typing import Annotated

from fastapi import APIRouter, Path, Query, Response
from pydantic import AfterValidator

from backend.app.errors import ApiErrorOut
from backend.commerce.accounts.authentication import ADMIN, BUYER, SELLER, SESSION
from backend.commerce.catalog.schemas import CatalogError
from backend.commerce.orders.schemas import validate_bigint

from . import service
from .schemas import AdminCasePage, CaseCreate, CaseDecision, CaseStatus, OrderCaseList, OrderCaseOut, RefundRecord

Identifier = Annotated[str, Path(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
Cursor = Annotated[str, Query(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
PageSize = Annotated[int, Query(ge=1, le=50)]
ERRORS = {
    401: {"model": CatalogError, "description": "Session required"},
    403: {"model": CatalogError, "description": "Role or shop membership required"},
    404: {"model": CatalogError, "description": "Order or case not found"},
    409: {"model": ApiErrorOut, "description": "Case state or policy conflict"},
}

buyer_router = APIRouter(prefix="/api/v1/orders", tags=["Order cases"], responses=ERRORS)
seller_router = APIRouter(prefix="/api/v1/shops", tags=["Order cases"], responses=ERRORS)
admin_router = APIRouter(prefix="/api/v1/admin", tags=["Order cases"], responses=ERRORS)


@buyer_router.get("/{order_id}/cases", operation_id="listBuyerOrderCases")
def list_buyer_cases(order_id: Identifier, buyer: BUYER, session: SESSION) -> OrderCaseList:
    return service.buyer_cases(session, buyer, int(order_id))


@buyer_router.post("/{order_id}/cases", operation_id="createBuyerOrderCase", status_code=201,
                   description="Report a missing delivery while shipping, or request a return within 7 days of receipt.")
def create_buyer_case(order_id: Identifier, body: CaseCreate, buyer: BUYER, session: SESSION,
                      response: Response) -> OrderCaseOut:
    result, created = service.create_case(session, buyer, int(order_id), body)
    response.status_code = 201 if created else 200
    return result


@seller_router.get("/{shop_id}/orders/{order_id}/cases", operation_id="listShopOrderCases")
def list_seller_cases(shop_id: Identifier, order_id: Identifier, seller: SELLER,
                      session: SESSION) -> OrderCaseList:
    return service.seller_cases(session, seller, int(shop_id), int(order_id))


@seller_router.post("/{shop_id}/order-cases/{case_id}/decide", operation_id="decideShopReturnCase",
                    description="Approve or reject a return request for this shop. Delivery issues require admin review.")
def decide_seller_case(shop_id: Identifier, case_id: Identifier, body: CaseDecision, seller: SELLER,
                       session: SESSION) -> OrderCaseOut:
    return service.decide_case(session, seller, int(case_id), body, int(shop_id))


@seller_router.post("/{shop_id}/order-cases/{case_id}/mark-returned", operation_id="markShopOrderReturned")
def mark_seller_returned(shop_id: Identifier, case_id: Identifier, seller: SELLER,
                         session: SESSION) -> OrderCaseOut:
    return service.mark_returned(session, seller, int(case_id), int(shop_id))


@seller_router.post("/{shop_id}/order-cases/{case_id}/record-refund", operation_id="recordShopCodRefund",
                    description="Record a manually verified COD refund with a reference; no bank transfer is initiated.")
def record_seller_refund(shop_id: Identifier, case_id: Identifier, body: RefundRecord, seller: SELLER,
                         session: SESSION) -> OrderCaseOut:
    return service.record_refund(session, seller, int(case_id), body, int(shop_id))


@admin_router.get("/order-cases", operation_id="adminListOrderCases")
def list_admin_cases(admin: ADMIN, session: SESSION, status: CaseStatus | None = None,
                     limit: PageSize = 20, before_case_id: Cursor | None = None) -> AdminCasePage:
    return service.admin_cases(session, status, limit, int(before_case_id) if before_case_id else None)


@admin_router.post("/order-cases/{case_id}/resolve", operation_id="adminResolveOrderCase",
                   description="Admin resolves a missing delivery or approves/rejects a return request.")
def resolve_admin_case(case_id: Identifier, body: CaseDecision, admin: ADMIN,
                       session: SESSION) -> OrderCaseOut:
    return service.decide_case(session, admin, int(case_id), body)


@admin_router.post("/order-cases/{case_id}/mark-returned", operation_id="adminMarkOrderReturned")
def mark_admin_returned(case_id: Identifier, admin: ADMIN, session: SESSION) -> OrderCaseOut:
    return service.mark_returned(session, admin, int(case_id))


@admin_router.post("/order-cases/{case_id}/record-refund", operation_id="adminRecordCodRefund")
def record_admin_refund(case_id: Identifier, body: RefundRecord, admin: ADMIN,
                        session: SESSION) -> OrderCaseOut:
    return service.record_refund(session, admin, int(case_id), body)
