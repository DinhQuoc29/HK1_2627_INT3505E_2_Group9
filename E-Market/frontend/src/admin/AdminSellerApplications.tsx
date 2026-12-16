import { useEffect, useState, type FormEvent } from "react";
import { AccountRequestError } from "../api/accounts";
import { approveSellerApplication, fetchSellerApplications, rejectSellerApplication,
  type SellerApplication } from "../api/onboarding";

function message(error: unknown) {
  return error instanceof AccountRequestError ? error.message : "Could not process this application.";
}

export function AdminSellerApplications({ userId }: { userId: string }) {
  const [status, setStatus] = useState<SellerApplication["status"]>("pending");
  const [items, setItems] = useState<SellerApplication[]>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string>();

  async function load(selected = status) {
    try {
      setItems((await fetchSellerApplications(userId, selected)).items);
      setError("");
    } catch (failure) { setError(message(failure)); }
  }

  useEffect(() => { void load(status); }, [userId, status]); // eslint-disable-line react-hooks/exhaustive-deps

  async function act(id: string, action: () => Promise<unknown>) {
    setBusy(id);
    setError("");
    try { await action(); await load(); }
    catch (failure) { setError(message(failure)); }
    finally { setBusy(undefined); }
  }

  function reject(event: FormEvent<HTMLFormElement>, id: string) {
    event.preventDefault();
    const form = event.currentTarget;
    const reason = String(new FormData(form).get("reason")).trim();
    void act(id, () => rejectSellerApplication(userId, id, reason));
  }

  return <section><h2>Seller applications</h2>
    <label>Status <select value={status} onChange={(event) => { setItems(undefined); setStatus(event.currentTarget.value as SellerApplication["status"]); }}>
      <option value="pending">Pending</option><option value="approved">Approved</option>
      <option value="rejected">Rejected</option>
    </select></label>
    {error && <p className="notice" role="alert">{error}</p>}
    {!items ? <p role="status">Loading applications…</p> : items.length === 0 ?
      <p>No applications in this status.</p> : items.map((item) => <article className="cart-group" key={item.id}>
        <h3>#{item.id} · {item.shop_name}</h3>
        <p>Applicant: {item.applicant_name} ({item.applicant_email})</p>
        <p>Shop URL name: {item.shop_slug} · Province: {item.province_code} · Phone: {item.contact_phone}</p>
        <p>Status: {item.status} · Submitted {new Date(item.created_at).toLocaleString()}</p>
        {item.rejection_reason && <p>Reason: {item.rejection_reason}</p>}
        {item.status === "pending" && <div>
          <button type="button" disabled={Boolean(busy)} onClick={() => void act(item.id,
            () => approveSellerApplication(userId, item.id))}>Approve and create shop</button>
          <form className="account-form" onSubmit={(event) => reject(event, item.id)}>
            <label>Reason for rejection<input name="reason" minLength={3} maxLength={500} required /></label>
            <button type="submit" disabled={Boolean(busy)}>Reject</button>
          </form>
        </div>}
      </article>)}
  </section>;
}
