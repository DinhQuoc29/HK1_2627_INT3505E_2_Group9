import { AccountRequestError, requestForBuyer } from "./accounts";
import type { Cart } from "./cart";

export type DeliveryAddress = {
  recipient_name: string;
  recipient_phone: string;
  address_line: string;
  ward: string;
  district: string;
  province_code: string;
  delivery_note?: string | null;
};

export type CheckoutConfirmation = {
  confirmation_key: string;
  items: { product_id: string; quantity: number; unit_price_vnd: string }[];
  delivery: DeliveryAddress;
  payment_method: "cod" | "vnpay";
  shipping_fees: { shop_id: string; shipping_fee_vnd: string }[];
};

export type SimulatedCheckoutReceipt = {
  checkout_id: string;
  confirmed_at: string;
  payment: { amount_vnd: string; paid_at: string };
  delivery?: DeliveryAddress;
  orders: {
    shop_order_id: string;
    shop_id: string;
    allocation_vnd: string;
    items: { product_id: string; purchased_name: string; unit_price_vnd: string; quantity: number; line_total_vnd: string }[];
  }[];
};

export type CodCheckoutReceipt = {
  checkout_id: string;
  confirmed_at: string;
  payment_method: "cod";
  delivery: DeliveryAddress;
  amount_due_vnd: string;
  orders: {
    shop_order_id: string;
    shop_id: string;
    status: "placed" | "confirmed" | "shipping" | "delivered" | "cancelled";
    items_subtotal_vnd: string;
    shipping_fee_vnd: string;
    amount_due_vnd: string;
    collection_status: "pending_collection" | "collected" | "voided";
    items: SimulatedCheckoutReceipt["orders"][number]["items"];
  }[];
};

export type VnpayCheckoutReceipt = {
  checkout_id: string;
  confirmed_at: string;
  payment_method: "vnpay";
  intent_status: "pending" | "paid" | "failed" | "expired" | "late_paid";
  amount_vnd: string;
  expires_at: string;
  paid_at: string | null;
  payment_url: string | null;
  delivery: DeliveryAddress;
  orders: {
    shop_order_id: string;
    shop_id: string;
    status: "awaiting_payment" | "paid" | "shipping" | "delivered" | "completed" | "cancelled";
    items_subtotal_vnd: string;
    shipping_fee_vnd: string;
    amount_vnd: string;
    items: SimulatedCheckoutReceipt["orders"][number]["items"];
  }[];
};

export type CheckoutReceipt = SimulatedCheckoutReceipt | CodCheckoutReceipt | VnpayCheckoutReceipt;

export function confirmCheckout(buyerId: string, confirmation: CheckoutConfirmation) {
  return requestForBuyer<CodCheckoutReceipt | VnpayCheckoutReceipt>(buyerId, "/checkouts", "POST", confirmation);
}

export function fetchCheckoutReceipt(buyerId: string, checkoutId: string) {
  return requestForBuyer<CheckoutReceipt>(buyerId, `/checkouts/${checkoutId}`);
}

export function checkoutStorageKey(buyerId: string) {
  return `emarket:checkout:${buyerId}`;
}

const conflictCodes = new Set([
  "cart_changed", "items_unavailable", "price_changed", "confirmation_key_conflict", "total_out_of_range",
  "shipping_fee_changed",
]);

export function checkoutConflict(error: unknown): { code: string; cart?: Cart } | undefined {
  if (!(error instanceof AccountRequestError) || error.status !== 409 || !error.body || typeof error.body !== "object") return;
  if ("code" in error.body && typeof error.body.code === "string" && conflictCodes.has(error.body.code)) {
    return { code: error.body.code, cart: "cart" in error.body && error.body.cart ? error.body.cart as Cart : undefined };
  }
}
