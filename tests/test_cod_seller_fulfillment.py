"""COD confirmation and dispatch are limited to the owning shop."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.main import app
from backend.commerce.audit import AuditEvent
from backend.commerce.catalog.models import Inventory
from backend.commerce.orders.models import CodOrderPayment, ShopOrder

from marketplace_helpers import checkout_db, login_all, market, pay, register, reviewed_cart  # noqa: F401
from test_cod_checkout import cod_confirmation


def test_cod_seller_can_confirm_and_dispatch_without_tracking(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        reviewed_cart(client, buyer, market.products)
        cart = client.get("/api/v1/cart", headers=buyer).json()
        receipt = pay(client, buyer, cod_confirmation(cart)).json()
        first, second = [entry["shop_order_id"] for entry in receipt["orders"]]
        shop = market.shops[0]
        seller = market.headers["seller"]
        base = f"/api/v1/shops/{shop}/orders/{first}"

        detail = client.get(base, headers=seller)
        assert detail.status_code == 200
        assert {key: detail.json()["delivery"][key] for key in cod_confirmation(cart)["delivery"]} == (
            cod_confirmation(cart)["delivery"])
        assert detail.json()["carrier_name"] is None
        assert client.get(base, headers=market.headers["other_seller"]).status_code == 403
        assert client.get(f"/api/v1/shops/{shop}/orders/{second}", headers=seller).status_code == 404
        assert client.post(f"{base}/confirm", headers=market.headers["other_seller"]).status_code == 403
        assert client.post(f"{base}/confirm", headers=buyer).status_code == 403

        early = client.post(f"{base}/dispatch", headers=seller)
        assert early.status_code == 409 and early.json()["code"] == "order_not_dispatchable"
        confirmed = client.post(f"{base}/confirm", headers=seller)
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["status"] == "confirmed" and confirmed.json()["confirmed_at"]
        assert client.post(f"{base}/confirm", headers=seller).json() == confirmed.json()
        assert client.post(f"{base}/dispatch", headers=buyer).status_code == 403
        assert client.post(f"{base}/dispatch", headers=market.headers["other_seller"]).status_code == 403

        dispatched = client.post(f"{base}/dispatch", headers=seller)
        assert dispatched.status_code == 200, dispatched.text
        assert dispatched.json()["status"] == "shipping" and dispatched.json()["dispatched_at"]
        assert dispatched.json()["carrier_name"] is None and dispatched.json()["tracking_number"] is None
        assert client.post(f"{base}/dispatch", headers=seller).json() == dispatched.json()
        assert client.post(f"{base}/deliver", headers=seller).status_code == 409
        assert client.post(f"/api/v1/orders/{first}/cancel", headers=buyer).status_code == 409
        assert client.get(f"/api/v1/orders/{first}", headers=buyer).json()["status"] == "shipping"

        # A second shop has its own cancellation and dispatch state.
        cancelled = client.post(f"/api/v1/orders/{second}/cancel", headers=buyer)
        assert cancelled.status_code == 200
        other_base = f"/api/v1/shops/{market.shops[1]}/orders/{second}"
        assert client.post(f"{other_base}/confirm", headers=market.headers["other_seller"]).status_code == 409
        assert client.post(f"{other_base}/dispatch", headers=market.headers["other_seller"]).status_code == 409

    with market.sessions() as session:
        assert session.get(ShopOrder, int(first)).status == "shipping"
        assert session.get(CodOrderPayment, int(first)).collection_status == "pending_collection"
        actions = session.scalars(select(AuditEvent.action).order_by(AuditEvent.id)).all()
        assert actions == ["order.confirmed", "order.dispatched"]


def test_cod_dispatch_and_buyer_cancellation_race(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        reviewed_cart(client, buyer, market.products[:1])
        cart = client.get("/api/v1/cart", headers=buyer).json()
        order_id = pay(client, buyer, cod_confirmation(cart)).json()["orders"][0]["shop_order_id"]
        base = f"/api/v1/shops/{market.shops[0]}/orders/{order_id}"
        assert client.post(f"{base}/confirm", headers=market.headers["seller"]).status_code == 200

    barrier = Barrier(2, timeout=5)

    def act(kind):
        with TestClient(app) as client:
            barrier.wait()
            if kind == "dispatch":
                return client.post(f"{base}/dispatch", headers=market.headers["seller"])
            return client.post(f"/api/v1/orders/{order_id}/cancel", headers=buyer)

    with ThreadPoolExecutor(max_workers=2) as pool:
        dispatch, cancel = pool.map(act, ("dispatch", "cancel"))
    assert sorted([dispatch.status_code, cancel.status_code]) == [200, 409]
    with market.sessions() as session:
        order = session.get(ShopOrder, int(order_id))
        due = session.get(CodOrderPayment, int(order_id))
        stock = session.get(Inventory, int(market.products[0])).quantity
        if dispatch.status_code == 200:
            assert order.status == "shipping" and due.collection_status == "pending_collection" and stock == 1
        else:
            assert order.status == "cancelled" and due.collection_status == "voided" and stock == 2
