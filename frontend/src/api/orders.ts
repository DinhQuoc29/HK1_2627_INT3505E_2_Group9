import { requestForBuyer } from "./accounts";
import type { DeliveryAddress } from "./checkout";

export type BuyerOrderSummary = {
  order_id: string;
  checkout_id: string;
  shop: { id: string; name: string; province_code: string };
  status: "awaiting_payment" | "paid" | "placed" | "confirmed" | "shipping" | "completed" | "delivered" | "cancelled";
  placed_at: string;
  payment_method: "simulated" | "cod" | "vnpay";
  allocation: { amount_vnd: string; reversed_at: string | null } | null;
  cod_payment: { items_subtotal_vnd: string; shipping_fee_vnd: string; amount_due_vnd: string;
                 collection_status: "pending_collection" | "collected" | "voided";
                 collected_at: string | null } | null;
};

export type BuyerOrderDetail = BuyerOrderSummary & {
  delivery: DeliveryAddress | null;
  confirmed_at: string | null;
  dispatched_at: string | null;
  delivered_at: string | null;
  cancelled_at: string | null;
  carrier_name: string | null;
  tracking_number: string | null;
  items: {
    product_id: string;
    purchased_name: string;
    unit_price_vnd: string;
    quantity: number;
    line_total_vnd: string;
  }[];
};

export type BuyerOrderPage = { items: BuyerOrderSummary[]; next_before_order_id: string | null };

export function fetchBuyerOrders(buyerId: string, beforeOrderId: string | null) {
  const query = beforeOrderId === null ? "" : `?${new URLSearchParams({ before_order_id: beforeOrderId })}`;
  return requestForBuyer<BuyerOrderPage>(buyerId, `/orders${query}`);
}

export function fetchBuyerOrder(buyerId: string, orderId: string) {
  return requestForBuyer<BuyerOrderDetail>(buyerId, `/orders/${orderId}`);
}

export function cancelBuyerOrder(buyerId: string, orderId: string) {
  return requestForBuyer<BuyerOrderDetail>(buyerId, `/orders/${orderId}/cancel`, "POST");
}

export function confirmBuyerReceipt(buyerId: string, orderId: string) {
  return requestForBuyer<BuyerOrderDetail>(buyerId, `/orders/${orderId}/confirm-receipt`, "POST");
}
