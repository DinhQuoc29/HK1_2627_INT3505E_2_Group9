from typing import Annotated

from fastapi import APIRouter, Path, Query
from pydantic import AfterValidator

from backend.commerce.accounts.authentication import SESSION, USER
from backend.commerce.catalog.schemas import CatalogError
from backend.commerce.orders.schemas import validate_bigint

from . import service
from .schemas import NotificationOut, NotificationPage

Identifier = Annotated[str, Path(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
Cursor = Annotated[str, Query(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
PageSize = Annotated[int, Query(ge=1, le=50)]

router = APIRouter(prefix="/api/v1/notifications", tags=["Notifications"], responses={
    401: {"model": CatalogError, "description": "Session required"},
    404: {"model": CatalogError, "description": "Notification not found"},
})


@router.get("", operation_id="listMyNotifications")
def list_my_notifications(user: USER, session: SESSION, limit: PageSize = 20,
                          before_notification_id: Cursor | None = None) -> NotificationPage:
    return service.list_notifications(session, user.user_id, limit,
                                      int(before_notification_id) if before_notification_id else None)


@router.post("/{notification_id}/read", operation_id="markMyNotificationRead")
def mark_my_notification_read(notification_id: Identifier, user: USER, session: SESSION) -> NotificationOut:
    return service.mark_read(session, user.user_id, int(notification_id))
