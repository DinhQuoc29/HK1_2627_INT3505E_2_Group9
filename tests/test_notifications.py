"""Order notifications are private and deduplicated across retries."""

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app.main import app
from backend.commerce.notifications.models import UserNotification

from marketplace_helpers import checkout_db, login_all, market, pay, register, reviewed_cart  # noqa: F401
from test_cod_checkout import cod_confirmation


def test_notification_inbox_tracks_cod_and_cases_without_duplicates(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        _, other_buyer = register(client)
        reviewed_cart(client, buyer, market.products)
        cart = client.get("/api/v1/cart", headers=buyer).json()
        body = cod_confirmation(cart)
        receipt = pay(client, buyer, body).json()
        first, second = [row["shop_order_id"] for row in receipt["orders"]]
        assert pay(client, buyer, body).status_code == 200

        seller = market.headers["seller"]
        other_seller = market.headers["other_seller"]
        admin = market.headers["admin"]
        first_inbox = client.get("/api/v1/notifications", headers=seller).json()
        second_inbox = client.get("/api/v1/notifications", headers=other_seller).json()
        assert [(item["kind"], item["order_id"]) for item in first_inbox["items"]] == [
            ("order_placed", first)]
        assert [(item["kind"], item["order_id"]) for item in second_inbox["items"]] == [
            ("order_placed", second)]
        assert first_inbox["unread_count"] == 1
        assert client.get("/api/v1/notifications", headers=buyer).json()["items"] == []
        assert client.get("/api/v1/notifications").status_code == 401

        base = f"/api/v1/shops/{market.shops[0]}/orders/{first}"
        assert client.post(f"{base}/confirm", headers=seller).status_code == 200
        assert client.post(f"{base}/dispatch", headers=seller).status_code == 200
        buyer_inbox = client.get("/api/v1/notifications", headers=buyer).json()
        assert [item["kind"] for item in buyer_inbox["items"]] == ["order_dispatched", "order_confirmed"]
        assert buyer_inbox["unread_count"] == 2
        target = buyer_inbox["items"][0]["id"]
        assert client.post(f"/api/v1/notifications/{target}/read", headers=other_buyer).status_code == 404
        marked = client.post(f"/api/v1/notifications/{target}/read", headers=buyer)
        assert marked.status_code == 200 and marked.json()["read_at"]
        assert client.post(f"/api/v1/notifications/{target}/read", headers=buyer).json() == marked.json()
        assert client.get("/api/v1/notifications", headers=buyer).json()["unread_count"] == 1

        issue = client.post(f"/api/v1/orders/{first}/cases", headers=buyer,
                            json={"kind": "delivery_issue", "reason": "not_received", "details": "Not here"})
        assert issue.status_code == 201
        case_id = issue.json()["id"]
        assert client.get("/api/v1/notifications", headers=admin).json()["items"][0]["kind"] == "case_opened"
        assert client.get("/api/v1/notifications", headers=seller).json()["items"][0]["kind"] == "case_opened"
        decision = {"decision": "confirm_delivered", "reason": "Carrier signature verified"}
        resolved = client.post(f"/api/v1/admin/order-cases/{case_id}/resolve", headers=admin, json=decision)
        assert resolved.status_code == 200 and resolved.json()["status"] == "resolved_delivered"
        assert client.post(f"/api/v1/admin/order-cases/{case_id}/resolve", headers=admin,
                           json=decision).status_code == 200
        assert client.get(f"/api/v1/orders/{first}", headers=buyer).json()["status"] == "delivered"
        assert client.get("/api/v1/notifications", headers=buyer).json()["items"][0]["kind"] == "case_decided"

    with market.sessions() as session:
        assert session.scalar(select(func.count()).select_from(UserNotification)) == 8
