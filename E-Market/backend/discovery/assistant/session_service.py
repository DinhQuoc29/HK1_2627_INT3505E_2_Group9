from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .models import AssistantExchange, AssistantSession

SESSION_PAGE_SIZE = 20
EXCHANGE_PAGE_SIZE = 50
CONTEXT_SIZE = 6
ASSISTANT_TEXT_LIMIT = 500
EXCHANGE_LEASE = timedelta(seconds=90)


@dataclass(frozen=True)
class ExchangeClaim:
    buyer_id: int
    session_id: UUID
    exchange_id: int
    exchange: dict
    attempt_id: UUID | None
    history: list[tuple[str, str]]
    prior_search: dict[str, str | None] | None
    outfit_context: dict | None = None
    shown_products: list[dict] | None = None


def _error(status: int, detail: str) -> HTTPException:
    return HTTPException(status, detail, headers={"Cache-Control": "no-store"})


def _owned_session(db: Session, buyer_id: int, session_id: UUID, *, lock: bool = False) -> AssistantSession:
    statement = select(AssistantSession).where(AssistantSession.id == session_id,
                                               AssistantSession.buyer_id == buyer_id)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    chat = db.scalar(statement)
    if chat is None:
        raise _error(404, "Chat not found.")
    return chat


def _session_summary(chat: AssistantSession) -> dict:
    return {"id": chat.id, "title": chat.title, "created_at": chat.created_at, "updated_at": chat.updated_at}


def _exchange_summary(exchange: AssistantExchange) -> dict:
    return {
        "id": str(exchange.id),
        "client_message_id": exchange.client_message_id,
        "content": exchange.content,
        "status": exchange.status,
        "retry_at": exchange.lease_expires_at,
        "reply": exchange.reply,
        "created_at": exchange.created_at,
        "updated_at": exchange.updated_at,
    }


def _session_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        updated_text, id_text = cursor.split("/", 1)
        updated_at = datetime.fromisoformat(updated_text)
        if updated_at.utcoffset() is None:
            raise ValueError
        return updated_at, UUID(id_text)
    except (ValueError, OverflowError):
        raise _error(422, "Invalid chat history cursor.") from None


def create_session(db: Session, buyer_id: int, session_id: UUID) -> dict:
    db.execute(insert(AssistantSession).values(id=session_id, buyer_id=buyer_id)
               .on_conflict_do_nothing(index_elements=[AssistantSession.id]))
    chat = _session_summary(_owned_session(db, buyer_id, session_id))
    db.commit()
    return chat


def rename_session(db: Session, buyer_id: int, session_id: UUID, title: str) -> dict:
    chat = _owned_session(db, buyer_id, session_id, lock=True)
    chat.title = title
    result = _session_summary(chat)
    db.commit()
    return result


def delete_session(db: Session, buyer_id: int, session_id: UUID) -> None:
    db.delete(_owned_session(db, buyer_id, session_id, lock=True))
    db.commit()


def list_sessions(db: Session, buyer_id: int, cursor: str | None) -> dict:
    statement = select(AssistantSession).where(AssistantSession.buyer_id == buyer_id)
    if cursor is not None:
        statement = statement.where(tuple_(AssistantSession.updated_at, AssistantSession.id) < _session_cursor(cursor))
    chats = list(db.scalars(statement.order_by(AssistantSession.updated_at.desc(), AssistantSession.id.desc())
                            .limit(SESSION_PAGE_SIZE + 1)))
    page = chats[:SESSION_PAGE_SIZE]
    next_cursor = None
    if len(chats) > SESSION_PAGE_SIZE:
        last = page[-1]
        next_cursor = f"{last.updated_at.isoformat()}/{last.id}"
    return {"items": [_session_summary(chat) for chat in page], "next_cursor": next_cursor}


def get_session(db: Session, buyer_id: int, session_id: UUID, before: str | None) -> dict:
    chat = _session_summary(_owned_session(db, buyer_id, session_id))
    statement = select(AssistantExchange).where(AssistantExchange.session_id == session_id)
    if before is not None:
        statement = statement.where(AssistantExchange.id < int(before))
    exchanges = list(db.scalars(statement.order_by(AssistantExchange.id.desc()).limit(EXCHANGE_PAGE_SIZE + 1)))
    page = exchanges[:EXCHANGE_PAGE_SIZE]
    return {
        "session": chat,
        "exchanges": [_exchange_summary(exchange) for exchange in reversed(page)],
        "next_before": str(page[-1].id) if len(exchanges) > EXCHANGE_PAGE_SIZE else None,
    }


def _model_context(db: Session, session_id: UUID) -> tuple[list[tuple[str, str]], dict[str, str | None] | None]:
    completed = select().where(
        AssistantExchange.session_id == session_id,
        AssistantExchange.status == "completed",
    ).order_by(AssistantExchange.id.desc())
    message = AssistantExchange.reply["message"].astext
    recent = list(db.execute(completed.add_columns(AssistantExchange.content, message).limit(CONTEXT_SIZE)))
    history = [(content, answer[:ASSISTANT_TEXT_LIMIT]) for content, answer in reversed(recent)]
    query = AssistantExchange.reply["query"].astext
    cap = AssistantExchange.reply["max_price_vnd"].astext
    latest_search = db.execute(completed.add_columns(query, cap).where(query.is_not(None)).limit(1)).first()
    prior_search = None
    if latest_search is not None:
        prior_search = {"query": latest_search[0], "max_price_vnd": latest_search[1]}
    return history, prior_search


def _outfit_context(db: Session, session_id: UUID) -> dict | None:
    completed = select(AssistantExchange.reply).where(
        AssistantExchange.session_id == session_id, AssistantExchange.status == "completed",
    ).order_by(AssistantExchange.id.desc())
    brief = db.scalar(completed.with_only_columns(AssistantExchange.reply["outfit_brief"]).where(
        AssistantExchange.reply["outfit_brief"].astext.is_not(None),
    ).limit(1))
    outfits = db.scalar(completed.with_only_columns(AssistantExchange.reply["outfits"]).where(
        AssistantExchange.reply["outfits"].astext.not_in(("[]", "null")),
    ).limit(1))
    if brief is None and outfits is None:
        return None
    return {"brief": brief, "outfits": outfits or []}


def _shown_products(db: Session, session_id: UUID) -> list[dict] | None:
    """Return the listings of the latest reply that showed products, in display order."""
    suggestions = AssistantExchange.reply["suggestions"]
    shown = db.scalar(select(suggestions).where(
        AssistantExchange.session_id == session_id, AssistantExchange.status == "completed",
        suggestions.astext.not_in(("[]", "null")),
    ).order_by(AssistantExchange.id.desc()).limit(1))
    if not shown:
        return None
    return [{"id": item["product"]["id"], "name": item["product"]["name"],
             "unit_price_vnd": item["product"]["unit_price_vnd"]} for item in shown]


def claim_exchange(db: Session, buyer_id: int, session_id: UUID, client_message_id: UUID,
                   content: str) -> ExchangeClaim:
    chat = _owned_session(db, buyer_id, session_id, lock=True)
    exchanges = select(AssistantExchange).where(AssistantExchange.session_id == session_id)
    exchange = db.scalar(exchanges.where(AssistantExchange.client_message_id == client_message_id))
    if exchange is not None and exchange.content != content:
        raise _error(409, "This message ID is already in use.")
    if exchange is not None and exchange.status == "completed":
        claim = ExchangeClaim(buyer_id, session_id, exchange.id, _exchange_summary(exchange), None, [], None)
        db.commit()
        return claim

    now = datetime.now(UTC)
    latest = db.scalar(exchanges.order_by(AssistantExchange.id.desc()).limit(1))
    if latest is not None and latest.status != "completed":
        if exchange is None or exchange.id != latest.id:
            raise _error(409, "Finish the previous message before sending a new one.")
        if latest.lease_expires_at is not None and latest.lease_expires_at > now:
            raise _error(409, "This message is still processing.")
    if exchange is None:
        exchange = AssistantExchange(session_id=session_id, client_message_id=client_message_id, content=content,
                                     created_at=now)
        db.add(exchange)
        if latest is None and chat.title == "New chat":
            chat.title = content[:60].rstrip()

    attempt_id = uuid4()
    exchange.status = "pending"
    exchange.attempt_id = attempt_id
    exchange.lease_expires_at = now + EXCHANGE_LEASE
    exchange.updated_at = chat.updated_at = now
    db.flush()
    history, prior_search = _model_context(db, session_id)
    claim = ExchangeClaim(buyer_id, session_id, exchange.id, _exchange_summary(exchange), attempt_id, history,
                          prior_search, _outfit_context(db, session_id), _shown_products(db, session_id))
    db.commit()
    return claim


def _finish_exchange(db: Session, claim: ExchangeClaim, reply: dict | None) -> dict | None:
    chat = _owned_session(db, claim.buyer_id, claim.session_id, lock=True)
    exchange = db.scalar(select(AssistantExchange).where(
        AssistantExchange.session_id == chat.id,
        AssistantExchange.id == claim.exchange_id,
        AssistantExchange.status == "pending",
        AssistantExchange.attempt_id == claim.attempt_id,
    ).execution_options(populate_existing=True))
    if exchange is None:
        db.rollback()
        return None

    exchange.status = "failed" if reply is None else "completed"
    exchange.attempt_id = None
    exchange.lease_expires_at = None
    exchange.reply = reply
    exchange.updated_at = chat.updated_at = datetime.now(UTC)
    result = _exchange_summary(exchange)
    db.commit()
    return result


def complete_exchange(db: Session, claim: ExchangeClaim, reply: dict) -> dict:
    result = _finish_exchange(db, claim, reply)
    if result is None:
        raise _error(409, "This message is being handled by another attempt.")
    return result


def fail_exchange(db: Session, claim: ExchangeClaim) -> None:
    _finish_exchange(db, claim, None)
