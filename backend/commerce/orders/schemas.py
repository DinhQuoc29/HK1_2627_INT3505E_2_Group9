import re
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, UUID4, field_validator, model_validator

from backend.commerce.cart.schemas import Amount, CartOut, CartProductId, CartQuantity, CartShop
from backend.commerce.catalog.schemas import CatalogError, PositiveDecimal

CheckoutCode = Literal[
    "cart_changed", "items_unavailable", "price_changed", "confirmation_key_conflict",
    "total_out_of_range", "shipping_fee_changed",
]
MAX_AMOUNT = 9_223_372_036_854_775_807


def validate_bigint(value: str) -> str:
    if int(value) > MAX_AMOUNT:
        raise ValueError("Value exceeds the PostgreSQL bigint range")
    return value


class ReviewedItem(CartQuantity):
    product_id: CartProductId
    unit_price_vnd: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]


class QuotedShippingFee(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shop_id: PositiveDecimal
    shipping_fee_vnd: Amount


class DeliveryAddress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    recipient_phone: str
    address_line: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
    ward: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    district: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    province_code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16)]
    delivery_note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None

    @field_validator("recipient_phone")
    @classmethod
    def normalize_phone(cls, value: str) -> str:
        number = "".join(character for character in value if character not in " .-")
        if re.fullmatch(r"\+?[0-9]{9,15}", number) is None:
            raise ValueError("Use a phone number with 9 to 15 digits, optionally starting with +")
        return number

    @field_validator("province_code")
    @classmethod
    def normalize_province(cls, value: str) -> str:
        code = value.upper()
        if re.fullmatch(r"[A-Z0-9-]+", code) is None:
            raise ValueError("Use a province or city code with letters, digits, or hyphens")
        return code


class CheckoutConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_key: UUID4
    items: Annotated[list[ReviewedItem], Field(min_length=1)]
    delivery: DeliveryAddress
    payment_method: Literal["cod", "vnpay"]
    shipping_fees: Annotated[list[QuotedShippingFee], Field(min_length=1)]

    @model_validator(mode="after")
    def unique_products_and_shops(self) -> Self:
        if len({item.product_id for item in self.items}) != len(self.items):
            raise ValueError("Each product can appear only once")
        if len({fee.shop_id for fee in self.shipping_fees}) != len(self.shipping_fees):
            raise ValueError("Each shop may have only one shipping fee")
        return self


class ReceiptItem(BaseModel):
    product_id: PositiveDecimal
    purchased_name: str
    unit_price_vnd: PositiveDecimal
    quantity: int
    line_total_vnd: PositiveDecimal


class ReceiptOrder(BaseModel):
    shop_order_id: PositiveDecimal
    shop_id: PositiveDecimal
    allocation_vnd: PositiveDecimal
    items: list[ReceiptItem]


class ReceiptPayment(BaseModel):
    amount_vnd: PositiveDecimal
    paid_at: AwareDatetime


class CheckoutReceipt(BaseModel):
    checkout_id: PositiveDecimal
    confirmed_at: AwareDatetime
    payment: ReceiptPayment
    orders: list[ReceiptOrder]
    delivery: DeliveryAddress | None = None


class CodReceiptOrder(BaseModel):
    shop_order_id: PositiveDecimal
    shop_id: PositiveDecimal
    status: Literal["placed", "confirmed", "shipping", "delivered", "cancelled"]
    items_subtotal_vnd: PositiveDecimal
    shipping_fee_vnd: Amount
    amount_due_vnd: PositiveDecimal
    collection_status: Literal["pending_collection", "collected", "voided"]
    items: list[ReceiptItem]


class CodCheckoutReceipt(BaseModel):
    checkout_id: PositiveDecimal
    confirmed_at: AwareDatetime
    payment_method: Literal["cod"] = "cod"
    delivery: DeliveryAddress
    amount_due_vnd: PositiveDecimal
    orders: list[CodReceiptOrder]


class VnpayReceiptOrder(BaseModel):
    shop_order_id: PositiveDecimal
    shop_id: PositiveDecimal
    status: Literal["awaiting_payment", "paid", "shipping", "delivered", "completed", "cancelled"]
    items_subtotal_vnd: PositiveDecimal
    shipping_fee_vnd: Amount
    amount_vnd: PositiveDecimal
    items: list[ReceiptItem]


class VnpayCheckoutReceipt(BaseModel):
    checkout_id: PositiveDecimal
    confirmed_at: AwareDatetime
    payment_method: Literal["vnpay"] = "vnpay"
    intent_status: Literal["pending", "paid", "failed", "expired", "late_paid"]
    amount_vnd: PositiveDecimal
    expires_at: AwareDatetime
    paid_at: AwareDatetime | None = None
    payment_url: str | None = None
    delivery: DeliveryAddress
    orders: list[VnpayReceiptOrder]


class CheckoutConflictOut(CatalogError):
    code: CheckoutCode
    cart: CartOut | None = None


OrderStatus = Literal["awaiting_payment", "paid", "placed", "confirmed", "shipping", "completed", "delivered", "cancelled"]
OrderConflictCode = Literal["order_not_cancellable", "inventory_capacity_exceeded", "order_not_receivable"]


class BuyerOrderAllocation(BaseModel):
    amount_vnd: PositiveDecimal
    reversed_at: AwareDatetime | None


class BuyerCodPayment(BaseModel):
    items_subtotal_vnd: PositiveDecimal
    shipping_fee_vnd: Amount
    amount_due_vnd: PositiveDecimal
    collection_status: Literal["pending_collection", "collected", "voided"]
    collected_at: AwareDatetime | None = None


class BuyerOrderSummary(BaseModel):
    order_id: PositiveDecimal
    checkout_id: PositiveDecimal
    shop: CartShop
    status: OrderStatus
    placed_at: AwareDatetime
    payment_method: Literal["simulated", "cod", "vnpay"]
    allocation: BuyerOrderAllocation | None
    cod_payment: BuyerCodPayment | None = None


class BuyerOrderDetail(BuyerOrderSummary):
    delivery: DeliveryAddress | None
    confirmed_at: AwareDatetime | None
    dispatched_at: AwareDatetime | None
    delivered_at: AwareDatetime | None
    cancelled_at: AwareDatetime | None
    carrier_name: str | None
    tracking_number: str | None
    items: list[ReceiptItem]


class BuyerOrderPage(BaseModel):
    items: list[BuyerOrderSummary]
    next_before_order_id: PositiveDecimal | None


class OrderConflictOut(CatalogError):
    code: OrderConflictCode
