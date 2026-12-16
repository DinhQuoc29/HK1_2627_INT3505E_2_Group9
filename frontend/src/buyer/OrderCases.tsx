import { useEffect, useState, type FormEvent } from "react";
import { AccountRequestError } from "../api/accounts";
import { createBuyerCase, fetchBuyerCases, type CaseCreate, type OrderCase } from "../api/cases";
import type { BuyerOrderDetail } from "../api/orders";
import { formatPrice } from "./catalogDisplay";

const REASONS = {
  not_received: "I have not received the parcel",
  damaged: "Damaged item",
  wrong_item: "Wrong item",
  not_as_described: "Not as described",
};

export function OrderCases({ userId, order }: { userId: string; order: BuyerOrderDetail }) {
  const [cases, setCases] = useState<OrderCase[]>();
  const [error, setError] = useState<string>();
  const [pending, setPending] = useState(false);

  async function load() {
    try {
      setCases((await fetchBuyerCases(userId, order.order_id)).items);
      setError(undefined);
    } catch (failure) {
      setError(failure instanceof AccountRequestError ? failure.message : "Could not load order cases.");
    }
  }

  useEffect(() => { void load(); }, [userId, order.order_id]);

  async function create(event: FormEvent<HTMLFormElement>, kind: CaseCreate["kind"]) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const body: CaseCreate = {
      kind,
      reason: kind === "delivery_issue" ? "not_received" : String(data.get("reason")) as CaseCreate["reason"],
      details: String(data.get("details") ?? "").trim(),
    };
    setPending(true);
    setError(undefined);
    try {
      await createBuyerCase(userId, order.order_id, body);
      form.reset();
      await load();
    } catch (failure) {
      setError(failure instanceof AccountRequestError ? failure.message : "Could not submit the request.");
    } finally {
      setPending(false);
    }
  }

  if (!["cod", "vnpay"].includes(order.payment_method)) return null;
  return <section className="cart-group order-cases">
    <div className="order-actions"><h2>Delivery and return cases</h2>
      <button className="account-secondary" type="button" onClick={() => void load()}>Refresh cases</button></div>
    {error && <p className="notice" role="alert">{error}</p>}
    {!cases ? <p role="status">Loading cases...</p> : <>
      {cases.length === 0 && <p className="muted">No issue or return request for this shop order.</p>}
      {cases.map((item) => <article className="case-card" key={item.id}>
        <h3>{item.kind === "delivery_issue" ? "Delivery issue" : "Return request"} · {item.status}</h3>
        <p>{REASONS[item.reason]}{item.details && ` · ${item.details}`}</p>
        <p>Opened {new Date(item.created_at).toLocaleString()}</p>
        {item.decision_reason && <p>Decision: {item.decision_reason}</p>}
        {item.refund_amount_vnd && <p>Refund amount: {formatPrice(item.refund_amount_vnd)}</p>}
        {item.refund_reference && <p>Refund reference: {item.refund_reference}</p>}
        {item.stock_restored_at && <p>Returned to shop: {new Date(item.stock_restored_at).toLocaleString()}</p>}
      </article>)}
      {order.status === "shipping" && !cases.some((item) => item.kind === "delivery_issue") &&
        <form className="account-form" onSubmit={(event) => void create(event, "delivery_issue")}>
          <h3>Report a missing delivery</h3>
          <label>What happened?<textarea name="details" rows={3} maxLength={1000} required /></label>
          <button type="submit" disabled={pending}>Send to admin</button>
        </form>}
      {order.status === "delivered" && !cases.some((item) => item.kind === "return_request") &&
        <form className="account-form" onSubmit={(event) => void create(event, "return_request")}>
          <h3>Request a return within 7 days</h3>
          <p className="muted">Accepted reasons: damage, wrong item, or not as described. The shop pays return shipping when approved.</p>
          <label>Reason<select name="reason" defaultValue="damaged">
            <option value="damaged">Damaged item</option><option value="wrong_item">Wrong item</option>
            <option value="not_as_described">Not as described</option>
          </select></label>
          <label>Details<textarea name="details" rows={3} maxLength={1000} required /></label>
          <button type="submit" disabled={pending}>Request return</button>
        </form>}
    </>}
  </section>;
}
