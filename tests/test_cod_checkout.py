"""COD orders keep shop-level dues separate from legacy simulated payments."""

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app.main import app
from backend.commerce.catalog.models import Inventory
from backend.commerce.orders.models import Checkout, CodOrderPayment, Payment, PaymentAllocation, ShopOrder

from marketplace_helpers import checkout_db, login_all, market, pay, register, reviewed_cart  # noqa: F401
from test_buyer_checkout import parallel_confirm, review, DELIVERY


def cod_confirmation(cart):
    return review(cart, payment_method="cod")


def test_cod_checkout_two_shops_replay_and_buyer_cancellation(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        admin = market.headers["admin"]
        for shop_id, fee in zip(market.shops, (15, 20), strict=True):
            response = client.patch(f"/api/v1/admin/shops/{shop_id}", headers=admin,
                                    json={"cod_shipping_fee_vnd": fee})
            assert response.status_code == 200, response.text
            assert response.json()["cod_shipping_fee_vnd"] == str(fee)
        assert client.patch(f"/api/v1/admin/shops/{market.shops[0]}", headers=buyer,
                            json={"cod_shipping_fee_vnd": 99}).status_code == 403

        reviewed_cart(client, buyer, market.products)
        cart = client.get("/api/v1/cart", headers=buyer).json()
        assert cart["cod_total_vnd"] == "135"
        body = cod_confirmation(cart)
        created = pay(client, buyer, body)
        assert created.status_code == 201, created.text
        receipt = created.json()
        assert receipt["payment_method"] == "cod" and "payment" not in receipt
        assert receipt["delivery"] == DELIVERY and receipt["amount_due_vnd"] == "135"
        assert [(order["status"], order["shipping_fee_vnd"], order["amount_due_vnd"])
                for order in receipt["orders"]] == [("placed", "15", "75"), ("placed", "20", "60")]
        assert all(order["collection_status"] == "pending_collection" for order in receipt["orders"])
        assert client.get(created.headers["Location"], headers=buyer).json() == receipt
        _, another_buyer = register(client)
        assert client.get(created.headers["Location"], headers=another_buyer).status_code == 404
        assert pay(client, buyer, body).status_code == 200
        assert pay(client, buyer, body).json() == receipt
        different_address = body | {"delivery": DELIVERY | {"address_line": "14 Pho Hue"}}
        assert pay(client, buyer, different_address).json()["code"] == "confirmation_key_conflict"
        assert client.get("/api/v1/cart", headers=buyer).json()["groups"] == []

        page = client.get("/api/v1/orders", headers=buyer).json()
        assert {order["status"] for order in page["items"]} == {"placed"}
        assert {order["cod_payment"]["amount_due_vnd"] for order in page["items"]} == {"75", "60"}
        assert all(order["allocation"] is None for order in page["items"])
        seller_page = client.get(f"/api/v1/shops/{market.shops[0]}/orders",
                                 headers=market.headers["seller"]).json()
        assert seller_page["items"][0]["status"] == "placed"
        assert seller_page["items"][0]["total_vnd"] == "75"

        first_order = receipt["orders"][0]["shop_order_id"]
        assert client.get(f"/api/v1/orders/{first_order}", headers=another_buyer).status_code == 404
        cancelled = client.post(f"/api/v1/orders/{first_order}/cancel", headers=buyer)
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["status"] == "cancelled"
        assert cancelled.json()["cod_payment"]["collection_status"] == "voided"
        assert client.post(f"/api/v1/orders/{first_order}/cancel", headers=buyer).status_code == 200
        with market.sessions.begin() as session:
            checkout = session.get(Checkout, int(receipt["checkout_id"]))
            assert checkout.payment_method == "cod"
            assert session.scalar(select(func.count()).select_from(Payment)) == 0
            assert session.scalar(select(func.count()).select_from(PaymentAllocation)) == 0
            assert session.scalar(select(func.count()).select_from(CodOrderPayment)) == 2
            assert [session.get(Inventory, int(product_id)).quantity for product_id in market.products] == [2, 1]
            assert [order.status for order in session.scalars(select(ShopOrder).order_by(ShopOrder.shop_id))] == [
                "cancelled", "placed",
            ]
        changed_fee = client.patch(f"/api/v1/admin/shops/{market.shops[1]}", headers=admin,
                                   json={"cod_shipping_fee_vnd": 30})
        assert changed_fee.status_code == 200
        assert pay(client, buyer, body).json()["amount_due_vnd"] == "135"


def test_cod_shipping_fee_change_requires_new_review(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        admin = market.headers["admin"]
        reviewed_cart(client, buyer, market.products)
        cart = client.get("/api/v1/cart", headers=buyer).json()
        body = cod_confirmation(cart)
        changed = client.patch(f"/api/v1/admin/shops/{market.shops[0]}", headers=admin,
                               json={"cod_shipping_fee_vnd": 17})
        assert changed.status_code == 200
        conflict = pay(client, buyer, body)
        assert conflict.status_code == 409 and conflict.json()["code"] == "shipping_fee_changed"
        assert conflict.json()["cart"]["groups"][0]["cod_shipping_fee_vnd"] == "17"
        with market.sessions.begin() as session:
            assert session.scalar(select(func.count()).select_from(Checkout)) == 0
            assert [session.get(Inventory, int(product_id)).quantity for product_id in market.products] == [2, 2]
        renewed = cod_confirmation(conflict.json()["cart"])
        assert pay(client, buyer, renewed).status_code == 201


def test_cod_checkout_concurrent_last_unit(checkout_db):
    sessions, (first, _) = checkout_db
    with TestClient(app) as client:
        _, buyer_a = register(client)
        _, buyer_b = register(client)
        with sessions.begin() as session:
            session.get(Inventory, int(first)).quantity = 1
        reviewed_cart(client, buyer_a, (first,))
        reviewed_cart(client, buyer_b, (first,))
        body_a = cod_confirmation(client.get("/api/v1/cart", headers=buyer_a).json())
        body_b = cod_confirmation(client.get("/api/v1/cart", headers=buyer_b).json())
        a, b = parallel_confirm((buyer_a, body_a), (buyer_b, body_b))
        assert sorted([a.status_code, b.status_code]) == [201, 409]
        loser = a if a.status_code == 409 else b
        assert loser.json()["code"] == "items_unavailable"
        with sessions.begin() as session:
            assert session.get(Inventory, int(first)).quantity == 0
            assert session.scalar(select(func.count()).select_from(CodOrderPayment)) == 1
