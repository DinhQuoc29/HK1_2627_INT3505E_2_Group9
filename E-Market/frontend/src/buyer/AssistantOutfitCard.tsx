import { useEffect, useRef, useState } from "react";
import { AccountRequestError } from "../api/accounts";
import { requestOutfitPreview, type AssistantOutfit } from "../api/assistant";
import type { AccountState } from "./BuyerAccount";
import { formatPrice } from "./catalogDisplay";
import { ProductCard } from "./ProductCard";

type SignedIn = Extract<AccountState, { status: "signed_in" }>;

export function AssistantOutfitCard({ outfit, account, sessionId, exchangeId, onReview, onSwap, showCartActions }: {
  outfit: AssistantOutfit;
  account: SignedIn;
  sessionId: string;
  exchangeId: string;
  onReview?: () => void;
  onSwap?: () => void;
  showCartActions: boolean;
}) {
  const [preview, setPreview] = useState<string>();
  const [previewError, setPreviewError] = useState<string>();
  const [loading, setLoading] = useState(false);
  const active = useRef(false);
  const loadingPreview = useRef(false);
  const complete = outfit.missing.length === 0 && outfit.pieces.length > 0;
  const canPreview = complete && outfit.pieces.every(({ product }) => product.primary_image_url);

  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

  async function loadPreview() {
    if (loadingPreview.current) return;
    loadingPreview.current = true;
    setPreviewError(undefined);
    setLoading(true);
    try {
      const request = (method: "GET" | "POST") =>
        requestOutfitPreview(account.buyer.id, sessionId, exchangeId, outfit.option, method);
      const result = await request("GET").catch((failure: unknown) => {
        if (active.current && failure instanceof AccountRequestError && failure.status === 404) {
          return request("POST");
        }
        throw failure;
      });
      if (active.current) setPreview(`data:${result.media_type};base64,${result.image_base64}`);
    } catch (failure) {
      if (active.current) {
        setPreviewError(failure instanceof Error ? failure.message : "The preview is unavailable. Try again.");
      }
    } finally {
      loadingPreview.current = false;
      if (active.current) setLoading(false);
    }
  }

  return (
    <section className="assistant-outfit" aria-label={`Outfit ${outfit.option}`}>
      <header>
        <h2>Outfit {outfit.option} <span>{outfit.title}</span></h2>
        <p><strong>{formatPrice(outfit.subtotal_vnd)}</strong> before shipping</p>
      </header>
      {!complete && <p className="muted">Partial outfit. Missing {outfit.missing.join(", ")}.</p>}
      {preview && (
        <figure className="assistant-outfit-preview">
          <img src={preview} alt={`Mannequin wearing outfit ${outfit.option}`} />
          <figcaption>AI styling preview</figcaption>
        </figure>
      )}
      <ul className="product-grid">
        {outfit.pieces.map(({ role, product, note }) => (
          <li key={role} className="assistant-suggestion">
            <span className="assistant-outfit-piece muted">{role}</span>
            <ProductCard product={product} account={account} showCartAction={showCartActions} />
            {note && <ul className="reason-list"><li>{note}</li></ul>}
          </li>
        ))}
      </ul>
      <div className="assistant-actions">
        {canPreview && !preview && (
          <button className="account-secondary" type="button" disabled={loading} onClick={() => void loadPreview()}>
            {loading ? "Preparing preview…" : previewError ? "Retry preview" : "Preview on mannequin"}
          </button>
        )}
        {complete && onSwap && <button className="account-secondary" type="button" onClick={onSwap}>Swap a piece</button>}
        {complete && onReview && <button className="account-secondary" type="button" onClick={onReview}>Review outfit</button>}
        {showCartActions && <a className="account-secondary" href="/cart">View cart</a>}
      </div>
      {previewError && <p className="notice" role="alert">{previewError}</p>}
    </section>
  );
}
