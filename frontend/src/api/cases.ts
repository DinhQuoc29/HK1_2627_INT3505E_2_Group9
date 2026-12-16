import { requestForBuyer } from "./accounts";

export type OrderCase = {
  id: string;
  order_id: string;
  shop_id: string;
  payment_method: "cod" | "vnpay";
  kind: "delivery_issue" | "return_request";
  reason: "not_received" | "damaged" | "wrong_item" | "not_as_described";
  details: string;
  status: "open" | "approved" | "rejected" | "resolved_delivered" | "resolved_cancelled" |
    "returned" | "refund_pending" | "refunded";
  created_at: string;
  decided_at: string | null;
  decision: string | null;
  decision_reason: string | null;
  returned_at: string | null;
  stock_restored_at: string | null;
  refund_amount_vnd: string | null;
  refunded_at: string | null;
  refund_reference: string | null;
};

export type CaseCreate = { kind: OrderCase["kind"]; reason: OrderCase["reason"]; details: string };
export type CaseDecision = {
  decision: "approve" | "reject" | "confirm_delivered" | "cancel_delivery";
  reason: string;
};

export const fetchBuyerCases = (userId: string, orderId: string) =>
  requestForBuyer<{ items: OrderCase[] }>(userId, `/orders/${orderId}/cases`);
export const createBuyerCase = (userId: string, orderId: string, body: CaseCreate) =>
  requestForBuyer<OrderCase>(userId, `/orders/${orderId}/cases`, "POST", body);
export const fetchSellerCases = (userId: string, shopId: string, orderId: string) =>
  requestForBuyer<{ items: OrderCase[] }>(userId, `/shops/${shopId}/orders/${orderId}/cases`);
export const decideSellerCase = (userId: string, shopId: string, caseId: string, body: CaseDecision) =>
  requestForBuyer<OrderCase>(userId, `/shops/${shopId}/order-cases/${caseId}/decide`, "POST", body);
export const markSellerReturned = (userId: string, shopId: string, caseId: string) =>
  requestForBuyer<OrderCase>(userId, `/shops/${shopId}/order-cases/${caseId}/mark-returned`, "POST");
export const recordSellerRefund = (userId: string, shopId: string, caseId: string, reference: string) =>
  requestForBuyer<OrderCase>(userId, `/shops/${shopId}/order-cases/${caseId}/record-refund`,
    "POST", { refund_reference: reference });

export const fetchAdminCases = (userId: string, status: string, before: string | null) => {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  if (before) params.set("before_case_id", before);
  return requestForBuyer<{ items: OrderCase[]; next_before_case_id: string | null }>(
    userId, `/admin/order-cases?${params}`);
};
export const decideAdminCase = (userId: string, caseId: string, body: CaseDecision) =>
  requestForBuyer<OrderCase>(userId, `/admin/order-cases/${caseId}/resolve`, "POST", body);
export const markAdminReturned = (userId: string, caseId: string) =>
  requestForBuyer<OrderCase>(userId, `/admin/order-cases/${caseId}/mark-returned`, "POST");
export const recordAdminRefund = (userId: string, caseId: string, reference: string) =>
  requestForBuyer<OrderCase>(userId, `/admin/order-cases/${caseId}/record-refund`, "POST", { refund_reference: reference });
