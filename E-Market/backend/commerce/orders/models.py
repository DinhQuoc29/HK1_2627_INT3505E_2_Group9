from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, Computed, DateTime, ForeignKey, ForeignKeyConstraint, Identity, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


class Checkout(Base):
    __tablename__ = "checkouts"
    __table_args__ = (UniqueConstraint("buyer_id", "confirmation_key"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    confirmation_key: Mapped[UUID]
    confirmation_fingerprint: Mapped[str] = mapped_column(Text)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    payment_method: Mapped[str] = mapped_column(Text)
    recipient_name: Mapped[str | None] = mapped_column(Text)
    recipient_phone: Mapped[str | None] = mapped_column(Text)
    address_line: Mapped[str | None] = mapped_column(Text)
    ward: Mapped[str | None] = mapped_column(Text)
    district: Mapped[str | None] = mapped_column(Text)
    province_code: Mapped[str | None] = mapped_column(Text)
    delivery_note: Mapped[str | None] = mapped_column(Text)


class ShopOrder(Base):
    __tablename__ = "shop_orders"
    __table_args__ = (UniqueConstraint("checkout_id", "shop_id"), UniqueConstraint("id", "checkout_id"))

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    checkout_id: Mapped[int] = mapped_column(ForeignKey("checkouts.id"))
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id"))
    status: Mapped[str] = mapped_column(Text, server_default="paid")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    carrier_name: Mapped[str | None] = mapped_column(Text)
    tracking_number: Mapped[str | None] = mapped_column(Text)


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (UniqueConstraint("shop_order_id", "product_id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    shop_order_id: Mapped[int] = mapped_column(ForeignKey("shop_orders.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    purchased_name: Mapped[str] = mapped_column(Text)
    purchased_unit_price: Mapped[int] = mapped_column(BigInteger)
    quantity: Mapped[int]


class Payment(Base):
    __tablename__ = "payments"

    checkout_id: Mapped[int] = mapped_column(ForeignKey("checkouts.id"), primary_key=True)
    amount: Mapped[int] = mapped_column(BigInteger)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PaymentAllocation(Base):
    __tablename__ = "payment_allocations"
    __table_args__ = (
        ForeignKeyConstraint(["shop_order_id", "checkout_id"], ["shop_orders.id", "shop_orders.checkout_id"]),
    )

    shop_order_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    checkout_id: Mapped[int] = mapped_column(ForeignKey("payments.checkout_id"))
    amount: Mapped[int] = mapped_column(BigInteger)
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CodOrderPayment(Base):
    __tablename__ = "cod_order_payments"

    shop_order_id: Mapped[int] = mapped_column(ForeignKey("shop_orders.id"), primary_key=True)
    items_subtotal_vnd: Mapped[int] = mapped_column(BigInteger)
    shipping_fee_vnd: Mapped[int] = mapped_column(BigInteger)
    amount_due_vnd: Mapped[int] = mapped_column(
        BigInteger, Computed("items_subtotal_vnd + shipping_fee_vnd", persisted=True))
    collection_status: Mapped[str] = mapped_column(Text, server_default="pending_collection")
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collection_actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    collection_reference: Mapped[str | None] = mapped_column(Text)


class VnpayPaymentIntent(Base):
    __tablename__ = "vnpay_payment_intents"

    checkout_id: Mapped[int] = mapped_column(ForeignKey("checkouts.id"), primary_key=True)
    txn_ref: Mapped[str] = mapped_column(Text, unique=True)
    amount_vnd: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    payment_url: Mapped[str] = mapped_column(Text)
    vnp_create_date: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_code: Mapped[str | None] = mapped_column(Text)
    transaction_no: Mapped[str | None] = mapped_column(Text)
    pay_date: Mapped[str | None] = mapped_column(Text)


class VnpayOrderAmount(Base):
    __tablename__ = "vnpay_order_amounts"

    shop_order_id: Mapped[int] = mapped_column(ForeignKey("shop_orders.id"), primary_key=True)
    items_subtotal_vnd: Mapped[int] = mapped_column(BigInteger)
    shipping_fee_vnd: Mapped[int] = mapped_column(BigInteger)
    amount_vnd: Mapped[int] = mapped_column(
        BigInteger, Computed("items_subtotal_vnd + shipping_fee_vnd", persisted=True))


class VnpayRefund(Base):
    __tablename__ = "vnpay_refunds"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    checkout_id: Mapped[int] = mapped_column(ForeignKey("vnpay_payment_intents.checkout_id"))
    shop_order_id: Mapped[int | None] = mapped_column(ForeignKey("shop_orders.id"))
    request_id: Mapped[str] = mapped_column(Text, unique=True)
    amount_vnd: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_code: Mapped[str | None] = mapped_column(Text)
    response_id: Mapped[str | None] = mapped_column(Text)
    transaction_no: Mapped[str | None] = mapped_column(Text)
