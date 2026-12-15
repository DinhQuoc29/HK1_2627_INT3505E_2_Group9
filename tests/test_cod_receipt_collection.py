"""Only the buyer can confirm receipt after the seller records COD collection."""

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.main import app
from backend.commerce.audit import AuditEvent
from backend.commerce.orders.models import CodOrderPayment, ShopOrder

from marketplace_helpers import checkout_db, login_all, market, pay, paid_checkout, register, reviewed_cart  # noqa: F401
from test_cod_checkout import cod_confirmation


def test_cod_collection_before_buyer_receipt_and_review(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        _, stranger = register(client)
        reviewed_cart(client, buyer, market.products[:1])
        cart = client.get("/api/v1/cart", headers=buyer).json()
        receipt = pay(client, buyer, cod_confirmation(cart)).json()
        order_id = receipt["orders"][0]["shop_order_id"]
        product_id = receipt["orders"][0]["items"][0]["product_id"]
        shop = market.shops[0]
        seller = market.headers["seller"]
        base = f"/api/v1/shops/{shop}/orders/{order_id}"
        buyer_path = f"/api/v1/orders/{order_id}"
        review = {"order_id": order_id, "product_id": product_id, "rating": 5, "body": "Received"}

        assert client.post(f"{buyer_path}/confirm-receipt", headers=buyer).json()["code"] == "order_not_receivable"
        assert client.post(f"{base}/record-collection", headers=seller).status_code == 409
        assert client.post(f"{base}/confirm", headers=seller).status_code == 200
        assert client.post(f"{base}/dispatch", headers=seller).status_code == 200
        detail = client.get(buyer_path, headers=buyer).json()
        assert detail["status"] == "shipping" and detail["delivery"]["recipient_phone"] == "0901234567"
        assert detail["carrier_name"] is None and detail["tracking_number"] is None
        assert detail["cod_payment"]["collection_status"] == "pending_collection"
        assert client.get(buyer_path, headers=stranger).status_code == 404
        assert client.post(f"{buyer_path}/confirm-receipt", headers=stranger).status_code == 404
        assert client.post(f"{buyer_path}/confirm-receipt", headers=seller).status_code == 403
        assert client.post("/api/v1/reviews", headers=buyer, json=review).json()["code"] == "review_not_allowed"
        assert client.post(f"{base}/record-collection", headers=market.headers["other_seller"]).status_code == 403
        assert client.post(f"{base}/record-collection", headers=buyer).status_code == 403

        collected = client.post(f"{base}/record-collection", headers=seller)
        assert collected.status_code == 200, collected.text
        assert collected.json()["status"] == "shipping"
        assert collected.json()["cod_payment"]["collection_status"] == "collected"
        assert collected.json()["cod_payment"]["collection_reference"] == f"COD-{order_id}"
        assert collected.json()["cod_payment"]["collected_at"]
        assert client.get(f"/api/v1/shops/{shop}/orders", headers=seller).json()["items"][0][
            "collection_status"] == "collected"
        assert client.post(f"{base}/record-collection", headers=seller).json() == collected.json()
        buyer_after_collection = client.get(buyer_path, headers=buyer).json()
        assert buyer_after_collection["cod_payment"]["collection_status"] == "collected"
        assert "collection_reference" not in buyer_after_collection["cod_payment"]

        delivered = client.post(f"{buyer_path}/confirm-receipt", headers=buyer)
        assert delivered.status_code == 200, delivered.text
        assert delivered.json()["status"] == "delivered" and delivered.json()["delivered_at"]
        assert delivered.json()["cod_payment"]["collection_status"] == "collected"
        assert client.post(f"{buyer_path}/confirm-receipt", headers=buyer).json() == delivered.json()
        assert client.post(f"{base}/deliver", headers=seller).status_code == 409
        assert client.post("/api/v1/reviews", headers=buyer, json=review).status_code == 201

    with market.sessions() as session:
        assert session.get(ShopOrder, int(order_id)).status == "delivered"
        due = session.get(CodOrderPayment, int(order_id))
        assert due.collection_status == "collected" and due.collection_actor_id is not None
        actions = session.scalars(select(AuditEvent.action).order_by(AuditEvent.id)).all()
        assert actions == ["order.confirmed", "order.dispatched", "order.cod_collected", "order.receipt_confirmed"]


def test_cod_buyer_cannot_confirm_before_collection_and_prepaid_is_unchanged(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        reviewed_cart(client, buyer, market.products[:1])
        cart = client.get("/api/v1/cart", headers=buyer).json()
        receipt = pay(client, buyer, cod_confirmation(cart)).json()
        order_id = receipt["orders"][0]["shop_order_id"]
        product_id = receipt["orders"][0]["items"][0]["product_id"]
        seller = market.headers["seller"]
        base = f"/api/v1/shops/{market.shops[0]}/orders/{order_id}"
        assert client.post(f"{base}/confirm", headers=seller).status_code == 200
        assert client.post(f"{base}/dispatch", headers=seller).status_code == 200
        blocked = client.post(f"/api/v1/orders/{order_id}/confirm-receipt", headers=buyer)
        assert blocked.status_code == 409 and blocked.json()["code"] == "order_not_receivable"
        assert "COD collection" in blocked.json()["detail"]
        detail = client.get(f"/api/v1/orders/{order_id}", headers=buyer).json()
        assert detail["status"] == "shipping" and detail["delivered_at"] is None
        assert detail["cod_payment"]["collection_status"] == "pending_collection"
        assert client.post("/api/v1/reviews", headers=buyer,
                           json={"order_id": order_id, "product_id": product_id,
                                 "rating": 5, "body": "Too early"}).status_code == 409
        with market.sessions() as session:
            assert session.scalars(select(AuditEvent.action).order_by(AuditEvent.id)).all() == [
                "order.confirmed", "order.dispatched",
            ]

        prepaid = paid_checkout(client, buyer, reviewed_cart(client, buyer, market.products[1:]))
        prepaid_id = prepaid["orders"][0]["shop_order_id"]
        assert client.post(f"/api/v1/orders/{prepaid_id}/confirm-receipt", headers=buyer).status_code == 409
        prepaid_base = f"/api/v1/shops/{market.shops[1]}/orders/{prepaid_id}"
        assert client.post(f"{prepaid_base}/record-collection", headers=market.headers["other_seller"]).status_code == 409
