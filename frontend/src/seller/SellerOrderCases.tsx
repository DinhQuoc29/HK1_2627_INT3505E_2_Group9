import { useEffect, useState, type FormEvent } from "react";
import { AccountRequestError } from "../api/accounts";
import { decideSellerCase, fetchSellerCases, markSellerReturned, recordSellerRefund,
  type OrderCase } from "../api/cases";
import { formatPrice } from "../buyer/catalogDisplay";

export function SellerOrderCases({ userId, shopId, orderId }: {
  userId: string; shopId: string; orderId: string;
}) {
  const [cases, setCases] = useState<OrderCase[]>();
  const [error, setError] = useState<string>();
  const [pending, setPending] = useState(false);

  async function load() {
    try {
      setCases((await fetchSellerCases(userId, shopId, orderId)).items);
      setError(undefined);
    } catch (failure) {
      setError(failure instanceof AccountRequestError ? failure.message : "Could not load order cases.");
    }
  }
  useEffect(() => { void load(); }, [userId, shopId, orderId]);

  async function act(action: () => Promise<unknown>) {
    setPending(true);
    setError(undefined);
    try {
      await action();
      await load();
    } catch (failure) {
      setError(failure instanceof AccountRequestError ? failure.message : "Could not update the case.");
    } finally {
      setPending(false);
    }
  }

  function decide(event: FormEvent<HTMLFormElement>, caseId: string) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void act(() => decideSellerCase(userId, shopId, caseId, {
      decision: String(data.get("decision")) as "approve" | "reject",
      reason: String(data.get("reason") ?? "").trim(),
    }));
  }

  function refund(event: FormEvent<HTMLFormElement>, caseId: string) {
    event.preventDefault();
    const reference = String(new FormData(event.currentTarget).get("refund_reference") ?? "").trim();
    void act(() => recordSellerRefund(userId, shopId, caseId, reference));
  }

  return <section className="cart-group order-cases">
    <div className="order-actions"><h2>Delivery and return cases</h2>
      <button className="account-secondary" type="button" onClick={() => void load()}>Refresh cases</button></div>
    {error && <p className="notice" role="alert">{error}</p>}
    {!cases ? <p role="status">Loading cases...</p> : cases.length === 0 ?
      <p className="muted">No cases for this order.</p> : cases.map((item) =>
        <article className="case-card" key={item.id}>
          <h3>{item.kind === "delivery_issue" ? "Missing delivery" : "Return request"} · {item.status}</h3>
          <p>Reason: {item.reason}{item.details && ` · ${item.details}`}</p>
          {item.decision_reason && <p>Decision: {item.decision_reason}</p>}
          {item.refund_amount_vnd && <p>Refund due: {formatPrice(item.refund_amount_vnd)}</p>}
          {item.refund_reference && <p>Refund reference: {item.refund_reference}</p>}
          {item.kind === "delivery_issue" && item.status === "open" && <p>Admin must resolve this delivery dispute.</p>}
          {item.kind === "return_request" && item.status === "open" && <form className="account-form"
            onSubmit={(event) => decide(event, item.id)}>
            <label>Decision<select name="decision" defaultValue="approve">
              <option value="approve">Approve</option><option value="reject">Reject</option>
            </select></label>
            <label>Reason<input name="reason" required minLength={5} maxLength={1000} /></label>
            <button type="submit" disabled={pending}>Save decision</button>
          </form>}
          {item.kind === "return_request" && item.status === "approved" &&
            <div><p>The shop pays return shipping. Restore stock only after the parcel arrives.</p>
              <button type="button" disabled={pending}
                onClick={() => void act(() => markSellerReturned(userId, shopId, item.id))}>Mark parcel returned</button></div>}
          {item.kind === "return_request" && item.status === "refund_pending" && item.payment_method === "cod" &&
            <form className="account-form" onSubmit={(event) => refund(event, item.id)}>
              <label>Verified refund reference<input name="refund_reference" required maxLength={200} /></label>
              <button type="submit" disabled={pending}>Record manual refund</button>
            </form>}
          {item.status === "refund_pending" && item.payment_method === "vnpay" &&
            <p>VNPay sandbox refund pending. An admin sends the refund from VNPay refunds.</p>}
        </article>)}
  </section>;
}
