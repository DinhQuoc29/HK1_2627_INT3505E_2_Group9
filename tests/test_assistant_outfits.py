from base64 import b64decode, b64encode
from email import policy
from email.parser import BytesParser
from io import BytesIO

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from backend.app.main import app
from backend.commerce.catalog.models import Inventory, Product, ProductImage
from backend.discovery.assistant import preview_service, routes, service
from backend.discovery.assistant.interpreter import SearchIntent
from backend.discovery.search.schemas import RankedProducts
from test_buyer_checkout import checkout_db, register  # noqa: F401
from test_shopping_assistant import chat, fresh_rate_limit, message, offline_composer  # noqa: F401

PHOTO = "https://m.media-amazon.com/images/I/demo.jpg"
BRIEF = {
    "occasion": "Beach dinner", "activities": "walking", "climate": "hot", "style": "relaxed",
    "owned": ["straw hat"], "total_budget_vnd": 1_000_000,
}


def intent(action, **fields):
    return SearchIntent.model_validate(
        {"action": action, "query": None, "max_price_vnd": None, "question": None} | fields,
    )


def direction(title, *pieces):
    return {"title": title, "pieces": [
        {"role": role, "query": query, "product_type": query.split()[-1],
         "priority": "hero" if index == 0 else "supporting"}
        for index, (role, query) in enumerate(pieces)
    ]}


@pytest.fixture
def outfits(checkout_db, monkeypatch):
    sessions, ids = checkout_db
    prices = {
        "Linen shirt": 450_000, "Cotton shirt": 300_000, "Navy shorts": 350_000, "Sand shorts": 250_000,
        "Tan sandals": 300_000, "Heel strap sandals": 180_000, "Canvas sneakers": 320_000,
        "Linen pants": 50_000, "Tan paper clips": 60_000, "Toddler shorts": 50_000,
        "Boy shorts": 50_000, "Black sandals": 50_000,
    }
    prices.update({f"Premium shorts {index}": 600_000 for index in range(1, 5)})
    with sessions.begin() as db:
        template = db.get(Product, int(ids[0]))
        products = [Product(name=name, unit_price=price, status="active", description="",
                            shop_id=template.shop_id, category_id=template.category_id)
                    for name, price in prices.items()]
        db.add_all(products)
        db.flush()
        product_ids = {product.name: product.id for product in products}
        db.add_all(Inventory(product_id=product.id, quantity=1) for product in products)
        db.add_all(ProductImage(product_id=product.id, position=0, url=PHOTO) for product in products)

    rankings = {
        "shirt": ["Linen pants", "Linen shirt", "Cotton shirt"],
        "shorts": ["Toddler shorts", "Boy shorts", "Navy shorts",
                   *[f"Premium shorts {index}" for index in range(1, 5)], "Sand shorts"],
        "tan sandals": ["Tan paper clips", "Tan sandals"], "canvas sneakers": ["Canvas sneakers"],
        "heel strap sandals": ["Black sandals", "Heel strap sandals"],
    }
    calls = []

    def rank(request):
        calls.append(request.q)
        return RankedProducts(product_ids=[product_ids[name] for name in rankings.get(request.q, [])
                                          if product_ids[name] in request.eligible_ids])

    monkeypatch.setattr(service, "request_ranking", rank)
    return sessions, product_ids, calls


def test_saved_outfits_fit_total_budget_and_swap_one_piece(outfits, monkeypatch):
    sessions, ids, rankings = outfits
    planned = intent("curate", outfit_brief=BRIEF, directions=[
        direction("Beach neutrals", ("shirt", "shirt"), ("shorts", "shorts"), ("sandals", "tan sandals")),
        direction("Casual beach walk", ("shirt", "shirt"), ("shorts", "shorts"), ("shoes", "canvas sneakers")),
    ])
    requests = []

    def interpret(content, _history, _prior, state=None, **_):
        requests.append(content)
        if content == "I need a beach outfit":
            return intent("clarify", question="What's your budget?", outfit_brief=BRIEF | {"total_budget_vnd": None})
        if content == "1 million VND":
            assert state["brief"]["occasion"] == "Beach dinner"
            return planned
        if content == "Swap the sandals on A":
            assert [option["option"] for option in state["options"]] == ["A", "B"]
            assert state["brief"]["total_budget_vnd"] == 1_000_000
            assert "id" not in state["options"][0]["pieces"][0]
            return intent("swap", option="A", role="sandals", query="heel strap sandals", product_type="sandals",
                          required_feature="heel strap")
        return intent("review", option="A")

    monkeypatch.setattr(routes.interpreter, "interpret", interpret)
    image_calls = []

    def generate(references):
        image_calls.append(references)
        if len(image_calls) == 2:
            raise HTTPException(429, "Preview quota reached")
        return b"mocked jpeg"

    monkeypatch.setattr(preview_service, "generate_image", generate)
    with TestClient(app) as client:
        _, owner = register(client)
        _, other = register(client)
        path = chat(client, owner)

        def send(content):
            response = client.post(f"{path}/messages", headers=owner, json=message(content))
            assert response.status_code == 200, response.text
            return response.json()

        assert send("I need a beach outfit")["reply"]["needs_clarification"]
        assert rankings == []
        reply = send("1 million VND")
        first, second = reply["reply"]["outfits"]
        assert [first["option"], second["option"]] == ["A", "B"]
        pieces = {piece["role"]: piece["product"]["name"] for piece in first["pieces"]}
        assert pieces == {"shirt": "Linen shirt", "shorts": "Sand shorts", "sandals": "Tan sandals"}
        assert first["subtotal_vnd"] == "1000000"
        assert int(second["subtotal_vnd"]) <= 1_000_000
        assert rankings == ["shirt", "shorts", "tan sandals", "canvas sneakers"]

        preview = f"{path}/exchanges/{reply['id']}/outfits/A/preview"
        assert client.get(preview, headers=owner).status_code == 404
        assert client.post(preview, headers=other).status_code == 404
        created = client.post(preview, headers=owner)
        assert created.status_code == 200, created.text
        assert b64decode(created.json()["image_base64"]) == b"mocked jpeg"
        assert client.get(preview, headers=owner).json() == created.json()
        assert client.post(preview, headers=owner).json() == created.json()
        assert image_calls == [[PHOTO] * 3]

        with sessions.begin() as db:
            db.get(Product, ids["Sand shorts"]).unit_price = 280_000
        swap = send("Swap the sandals on A")
        updated = swap["reply"]["outfits"][0]
        assert rankings[-1] == "heel strap sandals"
        assert updated["subtotal_vnd"] == "910000"
        assert [piece["product"]["name"] for piece in updated["pieces"]] == [
            "Linen shirt", "Sand shorts", "Heel strap sandals",
        ]
        new_preview = f"{path}/exchanges/{swap['id']}/outfits/A/preview"
        assert client.get(new_preview, headers=owner).status_code == 404
        assert client.post(new_preview, headers=owner).status_code == 429
        assert client.get(preview, headers=owner).json() == created.json()
        assert client.get(path, headers=owner).json()["exchanges"][-1]["reply"] == swap["reply"]
        assert send("Review outfit A")["reply"]["outfits"][0]["subtotal_vnd"] == "910000"
    assert len(requests) == 4


def test_partial_outfit_has_no_preview(outfits, monkeypatch):
    planned = intent("curate", outfit_brief=BRIEF, directions=[
        direction("Beach", ("shirt", "shirt"), ("shorts", "shorts"), ("sandals", "waterproof sandals")),
    ])
    monkeypatch.setattr(routes.interpreter, "interpret", lambda *_: planned)
    with TestClient(app) as client:
        _, owner = register(client)
        path = chat(client, owner)
        posted = client.post(f"{path}/messages", headers=owner, json=message("Beach outfit under 1 million VND"))
        assert posted.status_code == 200, posted.text
        result = posted.json()
        outfit = result["reply"]["outfits"][0]
        assert outfit["missing"] == ["sandals"]
        assert len(outfit["pieces"]) == 2
        preview = f"{path}/exchanges/{result['id']}/outfits/A/preview"
        assert client.post(preview, headers=owner).status_code == 409


def test_composer_notes_pieces_and_reports_clashing_piece_as_missing(outfits, monkeypatch):
    _, ids, _ = outfits
    planned = intent("curate", outfit_brief=BRIEF, directions=[
        direction("Beach neutrals", ("shirt", "shirt"), ("shorts", "shorts"), ("sandals", "tan sandals")),
    ])
    monkeypatch.setattr(routes.interpreter, "interpret", lambda *_, **__: planned)
    seen = []

    def compose(task, content, history, facts, listings):
        seen.append((task, facts))
        return "Option A keeps it relaxed; I couldn't find suitable shorts.", {
            str(ids["Linen shirt"]): "Breathable linen for a warm evening.",
        }, {str(ids["Sand shorts"])}

    monkeypatch.setattr(routes.composer, "compose", compose)
    with TestClient(app) as client:
        _, owner = register(client)
        path = chat(client, owner)
        reply = client.post(f"{path}/messages", headers=owner, json=message("Beach outfit")).json()["reply"]
    outfit = reply["outfits"][0]
    assert reply["message"].startswith("Option A keeps it relaxed")
    assert [piece["role"] for piece in outfit["pieces"]] == ["shirt", "sandals"]
    assert outfit["missing"] == ["shorts"]
    assert outfit["subtotal_vnd"] == "750000"
    assert outfit["pieces"][0]["note"] == "Breathable linen for a warm evening."
    assert outfit["pieces"][1]["note"] is None
    assert seen[0][0] == "outfit" and seen[0][1]["total_budget"] == "1,000,000 VND"


def test_preview_provider_posts_four_resized_references(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "a" * 32)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")
    photo = BytesIO()
    with Image.new("RGB", (650, 520), "navy") as fixture:
        fixture.save(photo, "JPEG")
    monkeypatch.setattr(preview_service.ImageFetcher, "fetch", lambda *_: photo.getvalue())
    calls = []

    def respond(request):
        calls.append(request)
        assert request.url.path.endswith("/@cf/black-forest-labs/flux-2-klein-4b")
        body = request.read()
        mime = f"Content-Type: {request.headers['content-type']}\r\n\r\n".encode()
        parts = {part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
                 for part in BytesParser(policy=policy.default).parsebytes(mime + body).iter_parts()}
        for index in range(4):
            with Image.open(BytesIO(parts[f"input_image_{index}"])) as reference:
                assert max(reference.size) <= 511
        assert "input_image_4" not in parts
        assert parts["width"] == b"768" and parts["height"] == b"1024"
        return httpx.Response(200, json={"result": {"image": b64encode(photo.getvalue()).decode()}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as provider:
        monkeypatch.setattr(httpx, "stream", provider.stream)
        generated = preview_service.generate_image([PHOTO] * 3)
    assert len(calls) == 1
    with Image.open(BytesIO(generated)) as result:
        assert result.format == "JPEG"
