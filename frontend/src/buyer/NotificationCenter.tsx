import { useEffect, useState } from "react";
import { AccountRequestError } from "../api/accounts";
import { fetchNotifications, markNotificationRead, type Notification, type NotificationPage } from "../api/notifications";
import type { AccountState } from "./BuyerAccount";
import { navigate } from "../navigation";

const LABELS: Record<Notification["kind"], string> = {
  order_placed: "New order placed",
  order_confirmed: "Seller confirmed the order",
  order_dispatched: "Order dispatched",
  order_delivered: "Delivery confirmed",
  order_cancelled: "Order cancelled",
  cod_collected: "COD collection recorded",
  case_opened: "New delivery or return case",
  case_decided: "Case decision recorded",
  return_received: "Returned parcel received",
  refund_recorded: "Manual refund recorded",
};

export function notificationHref(item: Notification, _role: string) {
  if (item.audience === "admin" && item.case_id) return "/admin/cases";
  if (item.audience === "seller") return `/seller/orders/${item.order_id}?shop=${item.shop_id}`;
  return `/orders/${item.order_id}`;
}

export function NotificationCenter({ account }: { account: AccountState }) {
  const [items, setItems] = useState<Notification[]>([]);
  const [unread, setUnread] = useState(0);
  const [cursor, setCursor] = useState<string | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [error, setError] = useState<string>();
  const [loading, setLoading] = useState(false);

  const user = account.status === "signed_in" ? account.buyer : null;

  async function load(before: string | null = null) {
    if (!user) return;
    setLoading(true);
    try {
      const page: NotificationPage = await fetchNotifications(user.id, before);
      setItems((current) => before ? [...current, ...page.items] : page.items);
      setUnread(page.unread_count);
      setCursor(before);
      setNext(page.next_before_notification_id);
      setError(undefined);
    } catch (failure) {
      setError(failure instanceof AccountRequestError ? failure.message : "Could not load notifications.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { if (user) void load(); }, [user?.id]);

  async function open(item: Notification) {
    if (!user || item.read_at) { navigate(notificationHref(item, user?.role ?? "buyer")); return; }
    try {
      const updated = await markNotificationRead(user.id, item.id);
      setItems((current) => current.map((entry) => entry.id === item.id ? updated : entry));
      setUnread((current) => Math.max(0, current - 1));
      window.dispatchEvent(new Event("emarket:notifications-updated"));
    } catch (failure) {
      setError(failure instanceof AccountRequestError ? failure.message : "Could not mark notification as read.");
    }
    navigate(notificationHref(item, user.role));
  }

  if (account.status === "loading") return <p role="status">Loading account...</p>;
  if (!user) return <section className="cart-group"><h1>Notifications</h1><p><a href="/sign-in">Sign in to view notifications.</a></p></section>;

  return <section className="cart-group notification-center">
    <div className="order-actions"><div><h1>Notifications</h1><p>{unread} unread</p></div>
      <button type="button" className="account-secondary" disabled={loading} onClick={() => void load()}>Refresh</button></div>
    {error && <p className="notice" role="alert">{error}</p>}
    {loading && !cursor && items.length === 0 ? <p role="status">Loading notifications...</p> : items.length === 0 ?
      <p>No notifications yet.</p> : <div className="notification-list">{items.map((item) =>
        <a key={item.id} href={notificationHref(item, user.role)}
          className={`notification-item${item.read_at ? "" : " notification-item--unread"}`}
          onClick={(event) => { event.preventDefault(); void open(item); }}>
          <strong>{LABELS[item.kind]}</strong>
          <span>Order #{item.order_id}{item.case_id ? ` · Case #${item.case_id}` : ""}</span>
          <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString()}</time>
        </a>)}</div>}
    {next && <button type="button" className="account-secondary" disabled={loading} onClick={() => void load(next)}>Older notifications</button>}
  </section>;
}
