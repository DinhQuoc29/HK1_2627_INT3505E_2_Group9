"""The COD migration preserves old demo orders and supports new per-shop dues."""

import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.commerce.accounts.models import User
from backend.commerce.catalog.models import Shop
from backend.commerce.orders.models import Checkout, CodOrderPayment, ShopOrder


MIGRATIONS = Path(__file__).resolve().parents[1] / "database" / "migrations"
COD_MIGRATION = MIGRATIONS / "012_cod_order_foundation.sql"


@pytest.fixture(params=["paid", "shipping", "completed", "cancelled"])
def upgraded_legacy_schema(request):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to a separate database ending in _test.")
    parsed = make_url(url)
    local = make_url(os.environ["DATABASE_URL"]).database if "DATABASE_URL" in os.environ else "emarket"
    if not parsed.database or not parsed.database.endswith("_test") or parsed.database == local:
        pytest.fail("TEST_DATABASE_URL must point to a separate database ending in _test.")

    schema = "migration_" + uuid4().hex
    engine = create_engine(url, hide_parameters=True)
    scoped = create_engine(url, hide_parameters=True, connect_args={"options": f"-c search_path={schema}"})
    with engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        with scoped.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            driver = connection.connection.driver_connection
            for migration in sorted(MIGRATIONS.glob("*.sql")):
                if migration == COD_MIGRATION:
                    break
                driver.execute(migration.read_text(encoding="utf-8"), prepare=False)

        with scoped.begin() as connection:
            buyer_id = connection.execute(text(
                "INSERT INTO users (email, full_name) VALUES ('legacy@example.invalid', 'Legacy Buyer') RETURNING id"
            )).scalar_one()
            shop_id = connection.execute(text(
                "INSERT INTO shops (slug, name, province_code) VALUES ('legacy-shop', 'Legacy Shop', 'HN') RETURNING id"
            )).scalar_one()
            checkout_id = connection.execute(text(
                "INSERT INTO checkouts (buyer_id, confirmation_key, confirmation_fingerprint) "
                "VALUES (:buyer_id, :key, 'legacy') RETURNING id"
            ), {"buyer_id": buyer_id, "key": uuid4()}).scalar_one()
            status = request.param
            now = datetime.now(UTC)
            order_id = connection.execute(text(
                "INSERT INTO shop_orders (checkout_id, shop_id, status, dispatched_at, delivered_at, cancelled_at) "
                "VALUES (:checkout_id, :shop_id, :status, :dispatched_at, :delivered_at, :cancelled_at) RETURNING id"
            ), {"checkout_id": checkout_id, "shop_id": shop_id, "status": status,
                "dispatched_at": now if status in {"shipping", "completed"} else None,
                "delivered_at": now if status == "completed" else None,
                "cancelled_at": now if status == "cancelled" else None}).scalar_one()
            connection.execute(text("INSERT INTO payments (checkout_id, amount) VALUES (:id, 100000)"),
                               {"id": checkout_id})
            connection.execute(text(
                "INSERT INTO payment_allocations (shop_order_id, checkout_id, amount, reversed_at) "
                "VALUES (:order_id, :checkout_id, 100000, :reversed_at)"
            ), {"order_id": order_id, "checkout_id": checkout_id,
                "reversed_at": now if status == "cancelled" else None})

        with scoped.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            for migration in sorted(MIGRATIONS.glob("*.sql")):
                if migration >= COD_MIGRATION:
                    connection.connection.driver_connection.execute(migration.read_text(encoding="utf-8"), prepare=False)
        yield scoped, buyer_id, shop_id, checkout_id, order_id, status
    finally:
        scoped.dispose()
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()


def test_upgrade_preserves_legacy_purchase_and_adds_cod_contract(upgraded_legacy_schema):
    engine, buyer_id, shop_id, checkout_id, order_id, status = upgraded_legacy_schema
    with Session(engine) as session:
        shop = session.get(Shop, shop_id)
        checkout = session.get(Checkout, checkout_id)
        order = session.get(ShopOrder, order_id)
        assert shop.cod_shipping_fee_vnd == 0
        assert checkout.payment_method == "simulated" and checkout.recipient_name is None
        assert order.status == status
        assert (order.dispatched_at is not None) == (status in {"shipping", "completed"})
        assert session.scalar(text("SELECT amount FROM payment_allocations WHERE shop_order_id = :id"),
                              {"id": order_id}) == 100000
        assert session.get(CodOrderPayment, order_id) is None

    for method in ("cod", "simulated"):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO checkouts (buyer_id, confirmation_key, confirmation_fingerprint, payment_method) "
                "VALUES (:buyer_id, :key, 'invalid-checkout', :method)"
            ), {"buyer_id": buyer_id, "key": uuid4(), "method": method})
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO checkouts (buyer_id, confirmation_key, confirmation_fingerprint) "
            "VALUES (:buyer_id, :key, 'no-method')"
        ), {"buyer_id": buyer_id, "key": uuid4()})


def test_fresh_schema_records_cod_due_per_shop(event_sessions):
    with event_sessions.begin() as session:
        buyer = User(email=f"cod-{uuid4().hex}@example.invalid", full_name="COD Buyer", role="buyer")
        shops = [Shop(slug=f"cod-{uuid4().hex[:10]}", name=name, province_code="HN",
                      cod_shipping_fee_vnd=fee)
                 for name, fee in (("First Shop", 15000), ("Second Shop", 20000))]
        session.add_all([buyer, *shops])
        session.flush()
        checkout = Checkout(
            buyer_id=buyer.id, confirmation_key=uuid4(), confirmation_fingerprint="cod-review",
            payment_method="cod", recipient_name="Nguyen Van A", recipient_phone="0901234567",
            address_line="12 Pho Hue", ward="Pho Hue", district="Hai Ba Trung", province_code="HN",
        )
        session.add(checkout)
        session.flush()
        for shop, subtotal in zip(shops, (100000, 80000), strict=True):
            order = ShopOrder(checkout_id=checkout.id, shop_id=shop.id, status="placed")
            session.add(order)
            session.flush()
            session.add(CodOrderPayment(shop_order_id=order.id, items_subtotal_vnd=subtotal,
                                        shipping_fee_vnd=shop.cod_shipping_fee_vnd))
        session.flush()
        dues = session.scalars(select(CodOrderPayment).order_by(CodOrderPayment.shop_order_id)).all()
        assert [(due.amount_due_vnd, due.collection_status) for due in dues] == [
            (115000, "pending_collection"), (100000, "pending_collection"),
        ]
        shops[0].cod_shipping_fee_vnd = 30000
        session.flush()
        assert dues[0].amount_due_vnd == 115000  # fee snapshot is immutable when shop settings change

    with pytest.raises(IntegrityError), event_sessions.begin() as session:
        due = session.scalars(select(CodOrderPayment).order_by(CodOrderPayment.shop_order_id)).first()
        due.collection_status = "collected"  # collected_at, actor and reference are required
        session.flush()

    with event_sessions.begin() as session:
        due = session.scalars(select(CodOrderPayment).order_by(CodOrderPayment.shop_order_id)).first()
        due.collection_status = "voided"  # cancellation before collection owes no refund
