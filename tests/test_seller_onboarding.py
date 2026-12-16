from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.main import app
from backend.commerce.accounts.models import User
from backend.commerce.audit import AuditEvent
from backend.commerce.catalog.models import Shop, ShopMember
from backend.commerce.onboarding.models import SellerApplication
from marketplace_helpers import checkout_db, login_all, market, pay, register, reviewed_cart  # noqa: F401
from test_cod_checkout import cod_confirmation

BASE = "/api/v1/seller-applications"
ADMIN = "/api/v1/admin/seller-applications"
FORM = {"shop_name": "My Book Shop", "shop_slug": "my-book-shop", "province_code": "HN",
        "contact_phone": "+84912345678"}


def test_buyer_application_admin_approval_preserves_buying(market):
    with TestClient(app) as client:
        login_all(client, market)
        buyer_id, buyer = register(client)
        admin = market.headers["admin"]
        assert client.post(BASE, json=FORM).status_code == 403  # Origin guard
        assert client.get(f"{BASE}/me").status_code == 401
        assert client.post(BASE, headers=market.headers["seller"], json=FORM).status_code == 403
        assert client.post(BASE, headers=buyer, json=FORM | {"shop_slug": "Bad Slug"}).status_code == 422
        submitted = client.post(BASE, headers=buyer, json=FORM)
        assert submitted.status_code == 201, submitted.text
        application = submitted.json()
        assert application["status"] == "pending" and application["user_id"] == str(buyer_id)
        assert client.post(BASE, headers=buyer, json=FORM).json()["code"] == "application_pending"
        assert client.get(f"{BASE}/me", headers=buyer).json()["items"][0]["id"] == application["id"]
        assert client.get(ADMIN, headers=buyer).status_code == 403
        assert client.get(ADMIN, headers=admin).json()["items"][0]["id"] == application["id"]
        assert client.post(f"{ADMIN}/{application['id']}/approve", headers=buyer).status_code == 403
        approved = client.post(f"{ADMIN}/{application['id']}/approve", headers=admin)
        assert approved.status_code == 200, approved.text
        shop_id = approved.json()["shop_id"]
        assert approved.json()["status"] == "approved" and shop_id
        assert client.post(f"{ADMIN}/{application['id']}/approve", headers=admin).json()["code"] == "application_reviewed"
        assert client.get("/api/v1/users/me", headers=buyer).json()["role"] == "seller"
        assert any(item["id"] == shop_id for item in client.get("/api/v1/users/me/shops", headers=buyer).json()["items"])
        assert client.get("/api/v1/cart", headers=buyer).status_code == 200
        assert client.get("/api/v1/orders", headers=buyer).status_code == 200
        reviewed_cart(client, buyer, market.products[:1])
        purchase = pay(client, buyer, cod_confirmation(client.get("/api/v1/cart", headers=buyer).json()))
        assert purchase.status_code == 201, purchase.text
    with market.sessions() as session:
        assert session.get(User, buyer_id).role == "seller"
        assert session.get(Shop, int(shop_id)).slug == FORM["shop_slug"]
        assert session.get(ShopMember, (int(shop_id), buyer_id)) is not None
        assert session.scalar(select(SellerApplication.shop_id).where(SellerApplication.id == int(application["id"]))) == int(shop_id)
        assert session.scalars(select(AuditEvent.action).where(AuditEvent.target_type == "seller_application")
                               .order_by(AuditEvent.id)).all() == ["seller_application.submitted", "seller_application.approved"]


def test_rejected_application_can_be_resubmitted_and_slug_conflict_is_safe(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        admin = market.headers["admin"]
        first = client.post(BASE, headers=buyer, json=FORM).json()
        rejected = client.post(f"{ADMIN}/{first['id']}/reject", headers=admin, json={"reason": "Missing details"})
        assert rejected.status_code == 200 and rejected.json()["rejection_reason"] == "Missing details"
        assert client.post(f"{ADMIN}/{first['id']}/reject", headers=admin,
                           json={"reason": "Again"}).json()["code"] == "application_reviewed"
        second = client.post(BASE, headers=buyer, json=FORM | {"shop_slug": "another-book-shop"})
        assert second.status_code == 201 and second.json()["id"] != first["id"]
        client.post("/api/v1/admin/shops", headers=admin,
                    json={"name": "Taken", "slug": "another-book-shop", "province_code": "HN"})
        collision = client.post(f"{ADMIN}/{second.json()['id']}/approve", headers=admin)
        assert collision.status_code == 409 and collision.json()["code"] == "slug_taken"
        assert client.get("/api/v1/users/me", headers=buyer).json()["role"] == "buyer"
        assert client.get(f"{BASE}/me", headers=buyer).json()["items"][0]["status"] == "pending"
