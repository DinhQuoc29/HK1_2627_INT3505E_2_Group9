import json as jsonlib
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.app import rate_limit
from backend.app.main import app
from backend.commerce.catalog.models import Inventory, Product
from backend.discovery.assistant import routes, service, session_service
from backend.discovery.assistant.interpreter import GroqInterpreter, InterpreterUnavailable, SearchIntent
from backend.discovery.assistant.models import AssistantExchange
from backend.discovery.search.schemas import RankedProducts
from test_buyer_checkout import ORIGIN, checkout_db, register  # noqa: F401

SESSIONS = "/api/v1/assistant/sessions"


def search_intent(query="shirt", cap=200_000):
    return SearchIntent(action="search", query=query, max_price_vnd=cap, question=None)


def chat(client, headers):
    chat_id = uuid4()
    created = client.post(SESSIONS, headers=headers, json={"session_id": str(chat_id)})
    assert created.status_code == 201, created.text
    assert created.headers["Cache-Control"] == "no-store"
    return f"{SESSIONS}/{chat_id}"


def message(content="Find a shirt under VND 200,000"):
    return {"client_message_id": str(uuid4()), "content": content}


@pytest.fixture(autouse=True)
def fresh_rate_limit():
    rate_limit.reset()


@pytest.fixture(autouse=True)
def offline_composer(monkeypatch):
    """Keep the deterministic reply wording unless a test supplies a composer."""
    def unavailable(*_args, **_kwargs):
        raise InterpreterUnavailable()

    monkeypatch.setattr(routes.composer, "compose", unavailable)


@pytest.mark.parametrize("prompt", ["Find a shirt under VND 200,000", "Tôi muốn mua áo sơ mi dưới 200 nghìn"])
def test_provider_request_and_strict_response(monkeypatch, prompt):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    calls = []

    def reply(url, *, headers, json: dict, timeout):
        calls.append(url)
        assert headers["Authorization"] == "Bearer test-key"
        assert json["response_format"]["json_schema"]["strict"] is True
        assert "Write every shopper-facing field in English" in json["messages"][0]["content"]
        context = jsonlib.loads(json["messages"][-1]["content"])
        assert context["reply_language"] == "English"
        assert context["message"] == prompt
        assert context["recent_exchanges"] == [{"shopper": "Find shirts", "assistant": "Which style?"}]
        assert context["prior_search"] == {"query": "shirt", "max_price_vnd": "220000"}
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "choices": [{"finish_reason": "stop", "message": {"content": jsonlib.dumps({
                "intent": search_intent().model_dump(exclude_none=True),
            })}}],
        })

    monkeypatch.setattr(httpx, "post", reply)
    actual = GroqInterpreter().interpret(prompt, [("Find shirts", "Which style?")],
                                         {"query": "shirt", "max_price_vnd": "220000"})
    assert actual == search_intent()
    assert len(calls) == 1


def provider_returns(monkeypatch, payload, seen=None):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")

    def reply(url, *, json, **_):
        if seen is not None:
            seen.append(jsonlib.loads(json["messages"][-1]["content"]))
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "choices": [{"finish_reason": "stop", "message": {"content": jsonlib.dumps(payload)}}],
        })

    monkeypatch.setattr(httpx, "post", reply)


@pytest.mark.parametrize(("question", "expected"), [
    ("Bạn đi dự dịp gì?", "What occasion are you dressing for?"),
    ("occasion", "What occasion are you dressing for?"),
    ("Is this for a daytime or evening wedding?", "Is this for a daytime or evening wedding?"),
])
def test_clarification_question_stays_in_english(monkeypatch, question, expected):
    provider_returns(monkeypatch, {"intent": {"action": "clarify", "topic": "occasion", "question": question,
                                              "outfit_brief": None}})
    intent = GroqInterpreter().interpret("I need an outfit. Ask me in Vietnamese.", [], None)
    assert intent.question == expected


def test_chat_reply_and_shown_products_reach_the_planner(monkeypatch):
    seen = []
    provider_returns(monkeypatch, {"intent": {"action": "chat", "reply": "Xin chào!"}}, seen)
    shown = [{"id": "7", "name": "Trail shoe", "unit_price_vnd": "500000"}]
    intent = GroqInterpreter().interpret("chào bạn", [], None, shown_products=shown)
    assert intent.action == "chat" and "build an outfit" in intent.reply
    assert seen[0]["shown_products"] == [{"number": 1, "name": "Trail shoe", "price_vnd": "500000"}]

    provider_returns(monkeypatch, {"intent": {"action": "answer", "products": [1, 1]}})
    with pytest.raises(InterpreterUnavailable):
        GroqInterpreter().interpret("compare them", [], None, shown_products=shown)


@pytest.mark.parametrize("payload", [
    {"action": "search", "query": "shirt", "max_price_vnd": "200000", "question": None},
    {"action": "search", "query": "", "max_price_vnd": 200000, "question": None},
    {"action": "clarify", "query": None, "max_price_vnd": None, "question": "  "},
    {"action": "unsupported", "query": None, "max_price_vnd": None, "question": None, "product_id": 1},
])
def test_invalid_model_output_maps_to_provider_failure(monkeypatch, payload):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")

    def reply(url, **_):
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "choices": [{"finish_reason": "stop", "message": {"content": jsonlib.dumps({"intent": payload})}}],
        })

    monkeypatch.setattr(httpx, "post", reply)
    with pytest.raises(InterpreterUnavailable):
        GroqInterpreter().interpret("a shirt", [], None)


def test_saved_chat_filters_catalog_and_replays_reply(checkout_db, monkeypatch):
    sessions, product_ids = checkout_db
    shirt_id, scarf_id = map(int, product_ids)
    with sessions.begin() as db:
        shirt = db.get(Product, shirt_id)
        shirt.name, shirt.unit_price = "Linen shirt", 200_000
        db.get(Product, scarf_id).unit_price = 200_001
        fixtures = [
            Product(shop_id=shirt.shop_id, category_id=shirt.category_id, name="Shirt", description="",
                    status=status, unit_price=100_000)
                for status in ["withdrawn", *["active"] * 6]
        ]
        db.add_all(fixtures)
        db.flush()
        db.add_all(Inventory(product_id=item.id, quantity=1) for item in fixtures)
        inactive, sold_after_search, *others = [item.id for item in fixtures]

    def rank(request):
        assert scarf_id not in request.eligible_ids
        assert inactive not in request.eligible_ids
        assert sold_after_search in request.eligible_ids
        with sessions.begin() as db:
            db.get(Inventory, sold_after_search).quantity = 0
        return RankedProducts(product_ids=[inactive, sold_after_search, scarf_id, shirt_id, shirt_id, *others])

    calls = []

    def interpret(content, history, prior_search, **_):
        calls.append((content, history, prior_search))
        return search_intent() if len(calls) == 1 else search_intent("linen shirt", 180_000)

    monkeypatch.setattr(routes.interpreter, "interpret", interpret)
    monkeypatch.setattr(service, "request_ranking", rank)
    with TestClient(app) as client:
        _, owner = register(client)
        _, other = register(client)
        path = chat(client, owner)
        initial = message("Tôi muốn mua áo sơ mi dưới 200 nghìn")
        assert client.get(path).status_code == 401
        assert client.get(path, headers=other).status_code == 404
        assert client.get(SESSIONS, headers=other).json()["items"] == []
        assert client.post(f"{path}/messages", headers=other, json=initial).status_code == 404
        bad_origin = client.post(f"{path}/messages", headers=owner | {"Origin": "https://example.invalid"}, json=initial)
        assert bad_origin.status_code == 403 and bad_origin.headers["Cache-Control"] == "no-store"
        invalid = client.post(f"{path}/messages", headers=owner, json=initial | {"content": " " * 1001})
        assert invalid.status_code == 422 and "input" not in invalid.json()["detail"][0]
        posted = client.post(f"{path}/messages", headers=owner, json=initial)
        assert posted.status_code == 200, posted.text
        result = posted.json()
        assert result["reply"]["max_price_vnd"] == "200000"
        assert [int(item["product"]["id"]) for item in result["reply"]["suggestions"]] == [shirt_id, *others[:4]]
        assert client.post(f"{path}/messages", headers=owner, json=initial).json() == result
        assert len(calls) == 1
        altered = client.post(f"{path}/messages", headers=owner, json=initial | {"content": "Find bags"})
        assert altered.status_code == 409
        assert client.get(path, headers=owner).json()["exchanges"] == [result]
        assert client.get(SESSIONS, headers=owner).json()["items"][0]["title"] == initial["content"]

        monkeypatch.setattr(service, "request_ranking", lambda request: RankedProducts(product_ids=request.eligible_ids))
        followup = client.post(f"{path}/messages", headers=owner, json=message("Try under 180k"))
        assert followup.status_code == 200, followup.text
        assert calls[1][1] == [(initial["content"], result["reply"]["message"])]
        assert calls[1][2] == {"query": "shirt", "max_price_vnd": "200000"}
        assert followup.json()["reply"]["max_price_vnd"] == "180000"
        assert client.get(f"{path}?before={followup.json()['id']}", headers=owner).json()["exchanges"] == [result]


def test_quota_search_failure_clarification_and_empty_match(checkout_db, monkeypatch):
    def interpret(content, *_):
        if content == "retry" and len(attempts) == 0:
            attempts.append(content)
            raise InterpreterUnavailable(rate_limited=True, retry_after="30")
        if content == "what can I buy":
            return SearchIntent(action="clarify", query=None, max_price_vnd=None, question="Which product?")
        if content == "beach outfit":
            return SearchIntent(action="unsupported", query=None, max_price_vnd=None, question=None)
        return search_intent("hat", None)

    attempts = []
    monkeypatch.setattr(routes.interpreter, "interpret", interpret)

    def unavailable(_):
        raise HTTPException(503, "Search temporarily unavailable")

    monkeypatch.setattr(service, "request_ranking", unavailable)
    with TestClient(app) as client:
        _, buyer = register(client)
        path = chat(client, buyer)
        payload = message("retry")
        quota = client.post(f"{path}/messages", headers=buyer, json=payload)
        assert quota.status_code == 429 and quota.headers["Retry-After"] == "30"
        assert quota.json()["client_message_id"] == payload["client_message_id"]
        assert client.get(path, headers=buyer).json()["exchanges"][0]["status"] == "failed"
        assert client.post(f"{path}/messages", headers=buyer, json=message()).status_code == 409
        assert client.post(f"{path}/messages", headers=buyer, json=payload).status_code == 503
        # The semantic ranker can return a catalog candidate without any evidence for this search.
        unrelated = int(checkout_db[1][1])
        monkeypatch.setattr(service, "request_ranking", lambda _: RankedProducts(product_ids=[unrelated]))
        recovered = client.post(f"{path}/messages", headers=buyer, json=payload).json()
        assert recovered["status"] == "completed" and recovered["reply"]["suggestions"] == []
        assert recovered["reply"]["max_price_vnd"] is None
        assert "couldn't find" in recovered["reply"]["message"]
        monkeypatch.setattr(service, "request_ranking", unavailable)
        clarified = client.post(f"{path}/messages", headers=buyer, json=message("what can I buy"))
        assert clarified.json()["reply"]["needs_clarification"] is True
        unsupported = client.post(f"{path}/messages", headers=buyer, json=message("beach outfit"))
        assert "one type of product" in unsupported.json()["reply"]["message"]


def test_saved_history_paginates_and_retains_older_search_context(checkout_db, monkeypatch):
    monkeypatch.setattr(session_service, "SESSION_PAGE_SIZE", 1)
    monkeypatch.setattr(session_service, "EXCHANGE_PAGE_SIZE", 1)
    monkeypatch.setattr(session_service, "CONTEXT_SIZE", 1)
    calls = []

    def interpret(content, history, prior_search, **_):
        calls.append((history, prior_search))
        if content == "Find a hat":
            return search_intent("hat", 100)
        return SearchIntent(action="clarify", query=None, max_price_vnd=None, question="Which color?")

    monkeypatch.setattr(routes.interpreter, "interpret", interpret)
    monkeypatch.setattr(service, "request_ranking", lambda _: RankedProducts(product_ids=[]))
    with TestClient(app) as client:
        _, buyer = register(client)
        older = chat(client, buyer)
        recent = chat(client, buyer)
        for prompt in ("Find a hat", "Something different", "Try again"):
            assert client.post(f"{recent}/messages", headers=buyer, json=message(prompt)).status_code == 200

        listed = client.get(SESSIONS, headers=buyer).json()
        assert listed["items"][0]["id"] == recent.rsplit("/", 1)[1]
        previous = client.get(SESSIONS, headers=buyer, params={"cursor": listed["next_cursor"]}).json()
        assert previous["items"][0]["id"] == older.rsplit("/", 1)[1]
        assert previous["next_cursor"] is None

        opened = client.get(recent, headers=buyer).json()
        assert opened["exchanges"][0]["content"] == "Try again"
        previous = client.get(recent, headers=buyer, params={"before": opened["next_before"]}).json()
        assert previous["exchanges"][0]["content"] == "Something different"
        assert calls[-1] == ([("Something different", "Which color?")], {"query": "hat", "max_price_vnd": "100"})


def test_simultaneous_send_and_stale_lease(checkout_db, monkeypatch):
    sessions, _ = checkout_db
    started, release = Event(), Event()

    def interpret(*_):
        started.set()
        assert release.wait(10)
        return SearchIntent(action="clarify", query=None, max_price_vnd=None, question="Which product?")

    monkeypatch.setattr(routes.interpreter, "interpret", interpret)
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        buyer_id, buyer = register(client)
        path = chat(client, buyer)
        first = message()
        pending = pool.submit(client.post, f"{path}/messages", headers=buyer, json=first)
        try:
            assert started.wait(10)
            saved = client.get(path, headers=buyer).json()["exchanges"][0]
            assert saved["status"] == "pending" and saved["retry_at"]
            assert client.post(f"{path}/messages", headers=buyer, json=first).status_code == 409
            assert client.post(f"{path}/messages", headers=buyer, json=message("Other")).status_code == 409
        finally:
            release.set()
        assert pending.result(timeout=10).status_code == 200

    with sessions() as db:
        chat_id, client_id = uuid4(), uuid4()
        session_service.create_session(db, buyer_id, chat_id)
        original = session_service.claim_exchange(db, buyer_id, chat_id, client_id, "Find a shirt")
        record = db.get(AssistantExchange, original.exchange_id)
        record.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
        retry = session_service.claim_exchange(db, buyer_id, chat_id, client_id, "Find a shirt")
        assert retry.exchange_id == original.exchange_id and retry.attempt_id != original.attempt_id
        with pytest.raises(HTTPException) as late:
            session_service.complete_exchange(db, original, {"message": "Late"})
        assert late.value.status_code == 409
        assert session_service.complete_exchange(db, retry, {"message": "Current"})["reply"]["message"] == "Current"


def test_composed_reply_notes_and_answers_about_shown_listings(checkout_db, monkeypatch):
    sessions, product_ids = checkout_db
    shirt_id = int(product_ids[0])
    with sessions.begin() as db:
        shirt = db.get(Product, shirt_id)
        shirt.name, shirt.unit_price, shirt.description = "Linen shirt", 150_000, "Breathable   linen weave."
        others = [Product(shop_id=shirt.shop_id, category_id=shirt.category_id, name=f"Cotton shirt {index}",
                          description="Soft cotton.", status="active", unit_price=120_000) for index in range(2)]
        db.add_all(others)
        db.flush()
        db.add_all(Inventory(product_id=item.id, quantity=2) for item in others)
        cotton_ids = [str(item.id) for item in others]

    planned = {"Find a shirt": search_intent(), "Compare the first two": SearchIntent(action="answer", products=[1, 2]),
               "And the fifth?": SearchIntent(action="answer", products=[5])}
    shown_seen, composed = [], []

    def interpret(content, history, prior_search, prior_outfit=None, *, shown_products=None):
        shown_seen.append(shown_products)
        return planned[content]

    def compose(task, content, history, facts, listings):
        composed.append((task, facts, listings))
        if task == "search":
            return "The linen shirt is the most breathable pick.", {
                str(shirt_id): "Breathable linen for hot days.", "999": "Ignored: not in the results.",
            }, {cotton_ids[1]}
        return "The linen shirt costs 150,000 VND; the cotton shirt is cheaper.", {}, set()

    monkeypatch.setattr(routes.interpreter, "interpret", interpret)
    monkeypatch.setattr(routes.composer, "compose", compose)
    monkeypatch.setattr(service, "request_ranking",
                        lambda request: RankedProducts(product_ids=[shirt_id, *map(int, cotton_ids)]))
    with TestClient(app) as client:
        _, buyer = register(client)
        path = chat(client, buyer)
        found = client.post(f"{path}/messages", headers=buyer, json=message("Find a shirt")).json()["reply"]
        assert found["message"] == "The linen shirt is the most breathable pick."
        reasons = {item["product"]["id"]: item["reasons"] for item in found["suggestions"]}
        assert reasons[str(shirt_id)][0] == "Breathable linen for hot days."
        assert not any(reason.startswith("Category:") for reason in reasons[str(shirt_id)])
        assert reasons[cotton_ids[0]][0].startswith("Category:")
        assert cotton_ids[1] not in reasons  # flagged off-topic by the writer
        assert composed[0][1]["budget_per_item"] == "200,000 VND"

        answered = client.post(f"{path}/messages", headers=buyer, json=message("Compare the first two")).json()
        assert answered["reply"]["message"].startswith("The linen shirt costs")
        assert answered["reply"]["suggestions"] == []
        task, _, listings = composed[-1]
        assert task == "answer"
        assert [item["id"] for item in listings] == [str(shirt_id), cotton_ids[0]]
        assert listings[0]["description"] == "Breathable linen weave." and listings[0]["stock"] > 0
        assert [item["id"] for item in shown_seen[1]] == [str(shirt_id), cotton_ids[0]]

        # The answer did not replace the shown list, so numbers still refer to the search results.
        missing = client.post(f"{path}/messages", headers=buyer, json=message("And the fifth?")).json()["reply"]
        assert missing["needs_clarification"] and "I showed 2 listings" in missing["message"]
        assert shown_seen[2] == shown_seen[1]


def test_outfit_title_rules():
    assert service.audience_of(["Men's linen shirt", "Classic leather belt"]) == "men"
    assert service.audience_of(["Men's shirt", "Women's loafers"]) == ""
    assert service.audience_of(["Women's dress"]) == "women"
    for title in ("hoyomi men's cargo jogger pants", "shower flip flops", "dasayo hiking shorts"):
        assert service.CASUAL.search(title)
    assert not service.CASUAL.search("men's slim fit chino pants")


def test_owner_can_rename_and_delete_saved_chat(checkout_db, monkeypatch):
    monkeypatch.setattr(routes.interpreter, "interpret", lambda *_: search_intent())
    monkeypatch.setattr(service, "request_ranking", lambda request: RankedProducts(product_ids=[]))
    with TestClient(app) as client:
        _, owner = register(client)
        _, other = register(client)
        first, second = chat(client, owner), chat(client, owner)
        assert client.post(f"{first}/messages", headers=owner, json=message("Find a shirt")).status_code == 200
        client.post(f"{second}/messages", headers=owner, json=message("Find a bag"))
        before = [item["id"] for item in client.get(SESSIONS, headers=owner).json()["items"]]

        assert client.patch(first, headers=ORIGIN, json={"title": "x"}).status_code == 401
        assert client.patch(first, headers=other, json={"title": "Mine"}).status_code == 404
        for bad in ({"title": "  "}, {"title": "x" * 61}, {"title": "ok", "extra": 1}, {}):
            assert client.patch(first, headers=owner, json=bad).status_code == 422
        renamed = client.patch(first, headers=owner, json={"title": "  Summer outfits  "})
        assert renamed.status_code == 200 and renamed.json()["title"] == "Summer outfits"
        assert renamed.headers["Cache-Control"] == "no-store"
        listed = client.get(SESSIONS, headers=owner).json()["items"]
        assert [item["id"] for item in listed] == before
        assert {item["title"] for item in listed} >= {"Summer outfits"}

        assert client.delete(first, headers=other).status_code == 404
        assert client.get(first, headers=owner).status_code == 200
        deleted = client.delete(first, headers=owner)
        assert deleted.status_code == 204 and deleted.headers["Cache-Control"] == "no-store"
        assert client.get(first, headers=owner).status_code == 404
        assert client.delete(first, headers=owner).status_code == 404
        assert client.post(f"{first}/messages", headers=owner, json=message()).status_code == 404
        assert first.rsplit("/", 1)[1] not in [item["id"] for item in client.get(SESSIONS, headers=owner).json()["items"]]
        assert client.get(second, headers=owner).status_code == 200
