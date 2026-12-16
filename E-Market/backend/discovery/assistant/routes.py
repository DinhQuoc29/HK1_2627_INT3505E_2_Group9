from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, Response

from backend.app.rate_limit import rate_limit
from backend.commerce.accounts.authentication import BUYER, SESSION

from . import composer as composer_service
from . import outfit_service, service, session_service
from .composer import Composer
from .interpreter import GroqInterpreter, InterpreterUnavailable
from .schemas import (
    CreateSession, ExchangeID, ExchangeView, RenameSession, SendMessage, SessionDetail, SessionPage, SessionSummary,
)

router = APIRouter(prefix="/api/v1/assistant", tags=["Shopping assistant"])
interpreter = GroqInterpreter()
composer = Composer()
PRIVATE_HEADERS = {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}


@router.post("/sessions", operation_id="createAssistantSession", status_code=201, response_model=SessionSummary,
             responses={201: {"headers": PRIVATE_HEADERS}, 404: {"description": "Session not found"}})
def create_session(body: CreateSession, buyer: BUYER, session: SESSION) -> dict:
    return session_service.create_session(session, buyer.user_id, body.session_id)


@router.get("/sessions", operation_id="listAssistantSessions", responses={200: {"headers": PRIVATE_HEADERS}})
def list_sessions(
    buyer: BUYER, session: SESSION, cursor: Annotated[str | None, Query(max_length=140)] = None,
) -> SessionPage:
    return session_service.list_sessions(session, buyer.user_id, cursor)


@router.get("/sessions/{session_id}", operation_id="getAssistantSession",
            responses={200: {"headers": PRIVATE_HEADERS}, 404: {"description": "Session not found"}})
def get_session(session_id: UUID, buyer: BUYER, session: SESSION, before: ExchangeID | None = None) -> SessionDetail:
    return session_service.get_session(session, buyer.user_id, session_id, before)


@router.patch("/sessions/{session_id}", operation_id="renameAssistantSession", response_model=SessionSummary,
              responses={200: {"headers": PRIVATE_HEADERS}, 404: {"description": "Session not found"}})
def rename_session(session_id: UUID, body: RenameSession, buyer: BUYER, session: SESSION) -> dict:
    return session_service.rename_session(session, buyer.user_id, session_id, body.title)


@router.delete("/sessions/{session_id}", operation_id="deleteAssistantSession", status_code=204,
               response_class=Response, responses={204: {"headers": PRIVATE_HEADERS},
                                                   404: {"description": "Session not found"}})
def delete_session(session_id: UUID, buyer: BUYER, session: SESSION) -> Response:
    session_service.delete_session(session, buyer.user_id, session_id)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post(
    "/sessions/{session_id}/messages", operation_id="sendAssistantMessage", response_model=ExchangeView,
    dependencies=[Depends(rate_limit("assistant", 30))],
    responses={
        200: {"headers": PRIVATE_HEADERS},
        404: {"description": "Session not found"},
        409: {"description": "Session has an unresolved message or the message ID was reused"},
        429: {"description": "Assistant rate limit reached"},
        503: {"description": "Assistant temporarily unavailable. Retry with the same message ID."},
    },
)
def send_message(session_id: UUID, body: SendMessage, buyer: BUYER, session: SESSION) -> dict | JSONResponse:
    claim = session_service.claim_exchange(session, buyer.user_id, session_id, body.client_message_id, body.content)
    if claim.attempt_id is None:
        return claim.exchange
    extra = {"shown_products": claim.shown_products} if claim.shown_products else {}
    try:
        if claim.outfit_context is None:
            intent = interpreter.interpret(body.content, claim.history, claim.prior_search, **extra)
        else:
            context = {
                "brief": claim.outfit_context["brief"],
                "options": [
                    {"option": outfit["option"], "title": outfit["title"], "missing": outfit["missing"], "pieces": [
                        {"role": piece["role"], "name": piece["product"]["name"][:120]}
                        for piece in outfit["pieces"]
                    ]}
                    for outfit in claim.outfit_context["outfits"]
                ],
            }
            intent = interpreter.interpret(body.content, claim.history, claim.prior_search, context, **extra)
        if intent.action == "answer":
            reply = composer_service.answer(session, composer, intent, claim.shown_products or [], body.content,
                                            claim.history)
        else:
            if intent.action in {"curate", "swap", "style", "review"}:
                reply = outfit_service.build_outfit_reply(session, intent, claim.outfit_context)
            else:
                reply = service.build_reply(session, intent)
            reply = composer_service.enrich(session, composer, intent, reply, body.content, claim.history,
                                            claim.outfit_context)
    except InterpreterUnavailable as error:
        session_service.fail_exchange(session, claim)
        return JSONResponse(
            status_code=429 if error.rate_limited else 503,
            content={"detail": "Assistant quota reached. Try again later." if error.rate_limited
                     else "The assistant is temporarily unavailable. Try again.",
                     "client_message_id": str(body.client_message_id)},
            headers={"Retry-After": error.retry_after} if error.retry_after is not None else None,
        )
    except HTTPException as error:
        if error.status_code != 503:
            raise
        session_service.fail_exchange(session, claim)
        return JSONResponse(status_code=503, content={"detail": "Search is temporarily unavailable. Try again.",
                                                      "client_message_id": str(body.client_message_id)})
    return session_service.complete_exchange(session, claim, reply.model_dump(mode="json"))
