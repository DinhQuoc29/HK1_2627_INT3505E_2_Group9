"""POST /api/v1/events: client gửi lô sự kiện hành vi (lượt xem, click, tìm kiếm...)."""
import uuid

from fastapi import APIRouter, Depends, Header, Response

from accounts.authentication import CurrentAuth, optional_auth
from common.errors import ProblemError
from common.ratelimit import rate_limited
from db import session_scope
from discovery.activity import service
from discovery.activity.schema import EventBatch, EventBatchResult

router = APIRouter(prefix="/api/v1")


@router.post("/events", status_code=202, response_model=EventBatchResult, dependencies=[Depends(rate_limited("events", "events_rate_limit_per_minute"))])
def record_events(
    body: EventBatch,
    response: Response,
    x_session_id: str = Header(..., max_length=64),
    auth: CurrentAuth | None = Depends(optional_auth),
):
    try:
        session_id = uuid.UUID(x_session_id)
    except ValueError:
        raise ProblemError(422, "validation-error", "Dữ liệu gửi lên không hợp lệ.",
                           errors=[{"field": "X-Session-Id", "message": "Phải là UUID."}])
    with session_scope() as s:
        stored, enabled = service.record(s, body.events, user_id=auth.user.id if auth else None, session_id=session_id)
    response.headers["Cache-Control"] = "no-store"
    return EventBatchResult(received=len(body.events), stored=stored, personalization_enabled=enabled)
