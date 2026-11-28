import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

import db
from accounts.model import User
from app import create_app
from catalog.model import Category, Product, Shop
from orders.model import Inventory


@pytest.fixture
def checkout_cart(monkeypatch):
    # Keep real request commits and rollbacks in savepoints, then discard all test rows.
    with db.engine.connect() as connection:
        connection.begin()
        monkeypatch.setattr(db, "SessionLocal", sessionmaker(
            bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint",
        ))
        with db.session_scope() as s:
            suffix = db.new_id()
            parent = Category(name=f"Test parent {suffix}", slug=f"test-parent-{suffix}", level=1)
            category = Category(name="Test books", slug=f"test-books-{suffix}", level=2, parent=parent)
            seller = User(email=f"{db.new_id()}@example.test", full_name="Test Seller", role="seller")
            s.add(seller)
            s.flush()
            product = Product(
                shop=Shop(owner_user_id=seller.id, name="Test Shop", province_code="01"),
                category=category, name="Test Book", name_normalized="test book", price=125_000,
            )
            s.add(product)
            s.flush()
            s.add(Inventory(product_id=product.id, quantity=5))
            product_id = product.id

        with TestClient(create_app(rate_limit_per_minute=0, email_backend="memory")) as client:
            signup = client.post("/api/v1/users", json={
                "email": f"{db.new_id()}@example.test", "password": "Matkhau123", "full_name": "Test Buyer",
            })
            assert signup.status_code == 201, signup.text
            client.headers["Authorization"] = f"Bearer {signup.json()['access_token']}"
            added = client.post("/api/v1/cart/items", json={"product_id": str(product_id), "quantity": 2})
            assert added.status_code == 200, added.text
            assert added.json()["subtotal_vnd"] == "250000"
            body = {
                "items": [{"product_id": str(product_id), "quantity": 2, "expected_unit_price": 125_000}],
                "shipping": {"name": "Test Buyer", "phone": "0912345678", "address": "123 Test Street"},
            }
            yield client, product_id, body


def available_stock(product_id):
    with db.session_scope() as s:
        return s.get(Inventory, product_id).quantity


def test_checkout_retry_and_cancellation_apply_stock_and_refund_once(checkout_cart):
    client, product_id, body = checkout_cart
    headers = {"Idempotency-Key": "same-checkout"}
    response = client.post("/api/v1/checkouts", headers=headers, json=body)
    assert response.status_code == 201, response.text
    checkout = response.json()
    assert checkout["total_amount"] == 250_000
    assert checkout["payment"]["status"] == "succeeded"
    (order,) = checkout["orders"]
    assert order["status"] == "paid"
    assert order["total_amount"] == 250_000
    assert client.get("/api/v1/cart").json()["groups"] == []
    assert available_stock(product_id) == 3

    replay = client.post("/api/v1/checkouts", headers=headers, json=body)
    assert replay.status_code == 200, replay.text
    assert replay.json() == checkout
    assert replay.headers["Location"] == response.headers["Location"]
    assert available_stock(product_id) == 3

    changed = {**body, "shipping": {**body["shipping"], "address": "456 Other Street"}}
    conflict = client.post("/api/v1/checkouts", headers=headers, json=changed)
    assert conflict.status_code == 409
    assert conflict.json()["type"] == "/problems/idempotency-key-conflict"

    cancellation = f"/api/v1/orders/{order['id']}/cancellation"
    cancelled = client.post(cancellation)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["refunded_amount"] == 250_000
    assert available_stock(product_id) == 5
    repeated = client.post(cancellation)
    assert repeated.status_code == 200, repeated.text
    assert repeated.json() == cancelled.json()
    payment = client.get(f"{response.headers['Location']}/payment").json()
    assert payment["refunded_amount"] == 250_000
    assert payment["allocations"][0]["status"] == "refunded"
    assert available_stock(product_id) == 5


@pytest.mark.parametrize("simulate, expected_unit_price, problem", [
    ("failed", 125_000, "payment-failed"),
    ("succeeded", 100_000, "price-changed"),
])
def test_rejected_checkout_preserves_cart_stock_and_confirmation_key(
    checkout_cart, simulate, expected_unit_price, problem,
):
    client, product_id, body = checkout_cart
    key = "retry-after-rejection"
    rejected_body = {
        **body, "simulate": simulate,
        "items": [{**body["items"][0], "expected_unit_price": expected_unit_price}],
    }
    rejected = client.post("/api/v1/checkouts", headers={"Idempotency-Key": key}, json=rejected_body)
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["type"] == f"/problems/{problem}"
    cart = client.get("/api/v1/cart").json()
    assert cart["groups"][0]["items"][0]["quantity"] == 2
    assert cart["subtotal_vnd"] == "250000"
    assert available_stock(product_id) == 5
    assert client.get("/api/v1/checkouts", params={"confirmation_key": key}).status_code == 404

    accepted = client.post("/api/v1/checkouts", headers={"Idempotency-Key": key}, json=body)
    assert accepted.status_code == 201, accepted.text
