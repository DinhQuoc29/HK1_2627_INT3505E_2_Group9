import { useEffect, useState, type FormEvent } from "react";
import { AccountRequestError } from "../api/accounts";
import { decideAdminCase, fetchAdminCases, markAdminReturned, recordAdminRefund,
  type CaseDecision, type OrderCase } from "../api/cases";
import { formatPrice } from "../buyer/catalogDisplay";

export function AdminOrderCases({ userId }: { userId: string }) {
  const [status, setStatus] = useState("open");
  const [cursor, setCursor] = useState<string | null>(null);
  const [page, setPage] = useState<{ items: OrderCase[]; next_before_case_id: string | null }>();
  const [error, setError] = useState<string>();
  const [pending, setPending] = useState(false);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let active = true;
    setPage(undefined);
    fetchAdminCases(userId, status, cursor).then(
      (result) => { if (active) { setPage(result); setError(undefined); } },
      (failure: unknown) => { if (active) setError(failure instanceof AccountRequestError ? failure.message : "Could not load cases."); },
    );
    return () => { active = false; };
  }, [userId, status, cursor, version]);

  async function act(action: () => Promise<unknown>) {
    setPending(true);
    setError(undefined);
    try {
      await action();
      setVersion((value) => value + 1);
    } catch (failure) {
      setError(failure instanceof AccountRequestError ? failure.message : "Could not update the case.");
    } finally {
      setPending(false);
    }
  }

  function decide(event: FormEvent<HTMLFormElement>, caseId: string) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void act(() => decideAdminCase(userId, caseId, {
      decision: String(data.get("decision")) as CaseDecision["decision"],
      reason: String(data.get("reason") ?? "").trim(),
    }));
  }

  function refund(event: FormEvent<HTMLFormElement>, caseId: string) {
    event.preventDefault();
    const reference = String(new FormData(event.currentTarget).get("refund_reference") ?? "").trim();
    void act(() => recordAdminRefund(userId, caseId, reference));
  }

  return <div className="order-cases">
    <div className="order-actions"><h2>Order cases</h2>
      <label>Status<select value={status} onChange={(event) => { setStatus(event.currentTarget.value); setCursor(null); }}>
        <option value="open">Open</option><option value="refund_pending">Refund pending</option>
        <option value="rejected">Rejected</option><option value="">All</option>
      </select></label>
      <button className="account-secondary" type="button" onClick={() => setVersion((value) => value + 1)}>Refresh</button>
    </div>
    {error && <p className="notice" role="alert">{error}</p>}
    {!page ? <p role="status">Loading order cases...</p> : page.items.length === 0 ?
      <p>No cases for this filter.</p> : page.items.map((item) =>
        <article className="cart-group case-card" key={item.id}>
          <h3>Case #{item.id} · Order #{item.order_id} · Shop #{item.shop_id}</h3>
          <p>{item.kind === "delivery_issue" ? "Missing delivery" : "Return request"} · {item.status} · {item.reason}</p>
          {item.details && <p>{item.details}</p>}
          {item.decision_reason && <p>Decision: {item.decision_reason}</p>}
          {item.refund_amount_vnd && <p>Refund due: {formatPrice(item.refund_amount_vnd)}</p>}
          {item.refund_reference && <p>Refund reference: {item.refund_reference}</p>}
          {(item.status === "open" || (item.kind === "return_request" && item.status === "rejected")) &&
            <form className="account-form" onSubmit={(event) => decide(event, item.id)}>
              <label>Decision<select name="decision" defaultValue={item.kind === "delivery_issue" ? "confirm_delivered" : "approve"}>
                {item.kind === "delivery_issue" ? <>
                  <option value="confirm_delivered">Confirm delivered with evidence</option>
                  <option value="cancel_delivery">Cancel delivery and handle money</option>
                </> : <><option value="approve">Approve return</option>
                  {item.status === "open" && <option value="reject">Reject return</option>}</>}
              </select></label>
              <label>Evidence or decision reason<input name="reason" required minLength={5} maxLength={1000} /></label>
              <button type="submit" disabled={pending}>Save decision</button>
            </form>}
          {item.kind === "delivery_issue" && item.decision === "cancel_delivery" && !item.stock_restored_at &&
            <div><p>Restore stock only when the parcel is physically back at the shop.</p>
              <button type="button" disabled={pending}
                onClick={() => void act(() => markAdminReturned(userId, item.id))}>Mark parcel returned</button></div>}
          {item.kind === "return_request" && item.status === "approved" && !item.stock_restored_at &&
            <button type="button" disabled={pending}
              onClick={() => void act(() => markAdminReturned(userId, item.id))}>Mark parcel returned</button>}
          {item.status === "refund_pending" && item.payment_method === "cod" && <form className="account-form"
            onSubmit={(event) => refund(event, item.id)}>
            <label>Verified refund reference<input name="refund_reference" required maxLength={200} /></label>
            <button type="submit" disabled={pending}>Record manual refund</button>
          </form>}
          {item.status === "refund_pending" && item.payment_method === "vnpay" &&
            <p>Send the refund from VNPay refunds. This case updates when the gateway confirms it.</p>}
        </article>)}
    {page && (cursor || page.next_before_case_id) && <nav className="pagination">
      {cursor && <button type="button" onClick={() => setCursor(null)}>Newest</button>}
      {page.next_before_case_id && <button type="button"
        onClick={() => setCursor(page.next_before_case_id)}>Older cases</button>}
    </nav>}
  </div>;
}
