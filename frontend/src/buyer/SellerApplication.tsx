import { useEffect, useState, type FormEvent } from "react";
import { AccountRequestError, getBuyerProfile, type BuyerProfile } from "../api/accounts";
import { fetchMySellerApplications, submitSellerApplication, type SellerApplication as Application } from "../api/onboarding";
import type { AccountState } from "./BuyerAccount";

function message(error: unknown) {
  return error instanceof AccountRequestError ? error.message : "Could not load seller registration. Try again.";
}

export function SellerApplication({ account, onUser }: {
  account: AccountState; onUser: (user: BuyerProfile) => void;
}) {
  const user = account.status === "signed_in" ? account.buyer : null;
  const [items, setItems] = useState<Application[]>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    if (!user) return;
    try {
      const result = await fetchMySellerApplications(user.id);
      setItems(result.items);
      setError("");
      if (result.items[0]?.status === "approved" && user.role === "buyer") {
        const profile = await getBuyerProfile();
        if (profile) onUser(profile);
      }
    } catch (failure) { setError(message(failure)); }
  }

  useEffect(() => { void load(); }, [user?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!user) return;
    const form = event.currentTarget;
    const values = new FormData(form);
    setBusy(true);
    setError("");
    try {
      await submitSellerApplication(user.id, {
        shop_name: String(values.get("shop_name")).trim(),
        shop_slug: String(values.get("shop_slug")).trim().toLowerCase(),
        province_code: String(values.get("province_code")).trim().toUpperCase(),
        contact_phone: String(values.get("contact_phone")).trim(),
      });
      form.reset();
      await load();
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }

  if (!user) return <div className="account-card"><h1>Become a seller</h1>
    <p>Please <a href="/sign-in">sign in</a> first.</p></div>;
  const latest = items?.[0];
  return <div className="account-card">
    <h1>Become a seller</h1>
    <p>Apply to open a shop. An admin will review your request.</p>
    {error && <p className="notice" role="alert">{error}</p>}
    {!items && <p role="status">Loading your application…</p>}
    {latest?.status === "pending" && <section role="status">
      <h2>Application pending</h2><p>{latest.shop_name} · {latest.shop_slug}</p>
      <p>Submitted {new Date(latest.created_at).toLocaleString()}.</p>
      <button type="button" onClick={() => void load()}>Refresh status</button>
    </section>}
    {latest?.status === "approved" && <section role="status"><h2>Application approved</h2>
      <p>Your shop <strong>{latest.shop_name}</strong> is ready.</p>
      <a href="/seller">Open Seller center</a></section>}
    {latest?.status === "rejected" && <p className="notice" role="status">
      Your previous application was declined: {latest.rejection_reason}. You may apply again.
    </p>}
    {items && user.role === "buyer" && latest?.status !== "pending" && <form className="account-form" onSubmit={submit}>
      <label>Shop name<input name="shop_name" maxLength={100} required /></label>
      <label>Shop URL name<input name="shop_slug" maxLength={100} pattern="[a-z0-9]+(-[a-z0-9]+)*"
        placeholder="my-shop" aria-describedby="shop-slug-help" required /></label>
      <p id="shop-slug-help">Use lowercase letters, numbers and hyphens.</p>
      <label>Province code<input name="province_code" maxLength={16} placeholder="HN" required /></label>
      <label>Contact phone<input name="contact_phone" type="tel" pattern="\+?[0-9]{9,15}"
        placeholder="+84912345678" required /></label>
      <button type="submit" disabled={busy}>{busy ? "Submitting…" : "Submit application"}</button>
    </form>}
    <p><a href="/account">← My account</a></p>
  </div>;
}
