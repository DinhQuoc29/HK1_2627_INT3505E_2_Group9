import { requestForBuyer } from "./accounts";

export type Notification = {
  id: string;
  kind: "order_placed" | "order_confirmed" | "order_dispatched" | "order_delivered" |
    "order_cancelled" | "cod_collected" | "case_opened" | "case_decided" |
    "return_received" | "refund_recorded";
  audience: "buyer" | "seller" | "admin";
  order_id: string;
  shop_id: string;
  case_id: string | null;
  created_at: string;
  read_at: string | null;
};
export type NotificationPage = {
  items: Notification[];
  unread_count: number;
  next_before_notification_id: string | null;
};

export const fetchNotifications = (userId: string, before: string | null = null) => {
  const params = before ? `?before_notification_id=${encodeURIComponent(before)}` : "";
  return requestForBuyer<NotificationPage>(userId, `/notifications${params}`);
};
export const markNotificationRead = (userId: string, id: string) =>
  requestForBuyer<Notification>(userId, `/notifications/${id}/read`, "POST");
