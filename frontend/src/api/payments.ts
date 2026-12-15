import { requestForBuyer } from "./accounts";

export type VnpayRefund = {
  id: string;
  checkout_id: string;
  shop_order_id: string | null;
  request_id: string;
  amount_vnd: string;
  status: "pending" | "sending" | "confirmed" | "failed" | "needs_review";
  created_at: string;
  finalized_at: string | null;
  response_code: string | null;
  response_id: string | null;
};

export const fetchVnpayRefunds = (userId: string) =>
  requestForBuyer<{ items: VnpayRefund[] }>(userId, "/admin/vnpay-refunds");

export const sendVnpayRefund = (userId: string, refundId: string) =>
  requestForBuyer<VnpayRefund>(userId, `/admin/vnpay-refunds/${refundId}/send`, "POST");
