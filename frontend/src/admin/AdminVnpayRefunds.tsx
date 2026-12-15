import { useEffect, useState } from "react";
import { AccountRequestError } from "../api/accounts";
import { fetchVnpayRefunds, sendVnpayRefund, type VnpayRefund } from "../api/payments";
import { formatPrice } from "../buyer/catalogDisplay";

export function AdminVnpayRefunds({ userId }: { userId: string }) {
  const [items, setItems] = useState<VnpayRefund[]>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string>();

  async function load() {
    try {
      setItems((await fetchVnpayRefunds(userId)).items);
      setError(undefined);
    } catch (failure) {
      setError(failure instanceof AccountRequestError ? failure.message : "Could not load VNPay refunds.");
    }
  }

  useEffect(() => { void load(); }, [userId]);

  async function send(id: string) {
    setPending(true);
    setError(undefined);
    try {
      await sendVnpayRefund(userId, id);
      await load();
    } catch (failure) {
      await load();
      setError(failure instanceof AccountRequestError ? failure.message : "Could not submit the refund.");
    } finally {
      setPending(false);
    }
  }

  return <section className="order-cases">
    <div className="order-actions"><h2>VNPay sandbox refunds</h2>
      <button type="button" className="account-secondary" onClick={() => void load()}>Refresh</button></div>
    <p>Refunds here use VNPay test credentials. An unclear response needs manual reconciliation with VNPay before another request.</p>
    {error && <p className="notice" role="alert">{error}</p>}
    {!items ? <p role="status">Loading refunds...</p> : items.length === 0 ? <p>No refund requests need attention.</p> :
      items.map((item) => <article className="cart-group case-card" key={item.id}>
        <h3>Refund #{item.id} · Checkout #{item.checkout_id}</h3>
        <p>{item.shop_order_id ? `Order #${item.shop_order_id}` : "Late payment"} · {formatPrice(item.amount_vnd)} · {item.status}</p>
        <p>Request ID: {item.request_id}</p>
        {item.response_code && <p>VNPay response: {item.response_code}</p>}
        {item.status === "pending" && <button type="button" disabled={pending}
          onClick={() => void send(item.id)}>Send sandbox refund</button>}
      </article>)}
  </section>;
}
