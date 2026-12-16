import os
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Request
from fastapi.responses import RedirectResponse
from pydantic import AfterValidator

from backend.commerce.accounts.authentication import ADMIN, SESSION
from backend.commerce.orders.schemas import validate_bigint

from . import service
from .schemas import VnpayIpnResponse, VnpayRefundOut, VnpayRefundPage

Identifier = Annotated[str, Path(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]

router = APIRouter(prefix="/api/v1/payments/vnpay", tags=["VNPay sandbox"])
admin_router = APIRouter(prefix="/api/v1/admin/vnpay-refunds", tags=["VNPay sandbox"])
reconcile_router = APIRouter(prefix="/api/v1/admin/vnpay-intents", tags=["VNPay sandbox"])


def _params(request: Request) -> dict[str, str] | None:
    pairs = list(request.query_params.multi_items())
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)) or len(pairs) > 50:
        return None
    return dict(pairs)


@router.get("/ipn", operation_id="acceptVnpaySandboxIpn")
def ipn(request: Request, session: SESSION) -> VnpayIpnResponse:
    params = _params(request)
    if params is None:
        return VnpayIpnResponse(RspCode="99", Message="Invalid query parameters")
    return VnpayIpnResponse(**service.settle_ipn(session, params))


@router.get("/return", operation_id="returnFromVnpaySandbox")
def payment_return(request: Request, session: SESSION) -> RedirectResponse:
    params = _params(request)
    if params is None:
        raise HTTPException(400, "Invalid VNPay return parameters")
    checkout_id = service.return_checkout_id(session, params)
    result = service.settle_ipn(session, params)
    if result["RspCode"] not in {"00", "02"}:
        raise HTTPException(400, "VNPay return could not be reconciled")
    origin = os.environ.get("EMARKET_APP_ORIGIN", "http://127.0.0.1:5173").rstrip("/")
    return RedirectResponse(f"{origin}/checkout/{checkout_id}", status_code=303)


def _refund_view(row) -> VnpayRefundOut:
    return VnpayRefundOut(
        id=str(row.id), checkout_id=str(row.checkout_id),
        shop_order_id=str(row.shop_order_id) if row.shop_order_id else None,
        request_id=row.request_id, amount_vnd=str(row.amount_vnd), status=row.status,
        created_at=row.created_at, finalized_at=row.finalized_at,
        response_code=row.response_code, response_id=row.response_id,
    )


@admin_router.get("", operation_id="adminListVnpayRefunds")
def list_refunds(admin: ADMIN, session: SESSION) -> VnpayRefundPage:
    return VnpayRefundPage(items=[_refund_view(row) for row in service.pending_refunds(session)])


@admin_router.post("/{refund_id}/send", operation_id="adminSendVnpayRefund")
def send_refund(refund_id: Identifier, admin: ADMIN, session: SESSION, request: Request) -> VnpayRefundOut:
    row = service.send_refund(session, int(refund_id), admin.user_id,
                              request.client.host if request.client else "127.0.0.1")
    return _refund_view(row)


@reconcile_router.post("/{checkout_id}/reconcile", operation_id="adminReconcileVnpayIntent")
def reconcile_payment(checkout_id: Identifier, admin: ADMIN, session: SESSION, request: Request) -> dict[str, str]:
    return service.reconcile_intent(session, int(checkout_id),
                                    request.client.host if request.client else "127.0.0.1")
