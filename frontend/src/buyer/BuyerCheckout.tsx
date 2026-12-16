import { useEffect, useRef, useState, type FormEvent } from "react";
import { AccountRequestError } from "../api/accounts";
import { canCheckout, fetchBuyerCart, type Cart } from "../api/cart";
import { checkoutConflict, checkoutStorageKey, confirmCheckout, fetchCheckoutReceipt, type CheckoutConfirmation, type DeliveryAddress,
  type CheckoutReceipt as Receipt } from "../api/checkout";
import type { AccountState } from "./BuyerAccount";
import { PageTitle, formatPrice } from "./catalogDisplay";
import { navigate } from "../navigation";

export function BuyerCheckout({ account, checkoutId }: { account: AccountState; checkoutId?: string }) {
  return (
    <>
      <PageTitle icon={checkoutId ? "check" : "shield"} title={checkoutId ? "Checkout receipt" : "Review your checkout"} subtitle={checkoutId ? undefined : "One checkout, with an order for each shop."} />
      {account.status === "loading" && <p role="status">Loading your session...</p>}
      {account.status === "guest" && <p><a href="/sign-in">Sign in</a> to continue.</p>}
      {account.status === "error" && <p role="alert">Your session could not load. Reload the page to try again.</p>}
      {account.status === "signed_in" && (checkoutId
        ? <CheckoutReceipt key={`${account.buyer.id}:${checkoutId}`} buyerId={account.buyer.id} checkoutId={checkoutId} />
        : <CheckoutReview key={account.buyer.id} buyerId={account.buyer.id} buyerName={account.buyer.full_name} />)}
    </>
  );
}

type PendingConfirmation = { body: CheckoutConfirmation; blocked?: true };

function CheckoutReview({ buyerId, buyerName }: { buyerId: string; buyerName: string }) {
  const storageKey = checkoutStorageKey(buyerId);
  const [cart, setCart] = useState<Cart>();
  const [pending, setPending] = useState<PendingConfirmation>();
  const [oldPrices, setOldPrices] = useState<CheckoutConfirmation["items"]>([]);
  const [error, setError] = useState<string>();
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [paymentMethod, setPaymentMethod] = useState<CheckoutConfirmation["payment_method"]>("cod");
  const [delivery, setDelivery] = useState<DeliveryAddress>({
    recipient_name: buyerName, recipient_phone: "", address_line: "", ward: "", district: "",
    province_code: "", delivery_note: "",
  });
  const inFlight = useRef(false);

  function setDeliveryField(field: keyof DeliveryAddress, value: string) {
    setDelivery((current) => ({ ...current, [field]: value }));
  }

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const stored = sessionStorage.getItem(storageKey);
        const saved: PendingConfirmation | undefined = stored ? JSON.parse(stored) : undefined;
        if (saved?.body?.payment_method === "cod" || saved?.body?.payment_method === "vnpay") {
          setPending(saved);
        } else {
          if (stored) sessionStorage.removeItem(storageKey);
          const current = await fetchBuyerCart(buyerId);
          if (active) setCart(current);
        }
      } catch (failure) {
        if (active) setError(failure instanceof AccountRequestError ? failure.message : "Could not load checkout. Reload the page to try again.");
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => { active = false; };
  }, [buyerId, storageKey]);

  async function submit(body: CheckoutConfirmation) {
    if (inFlight.current) return;
    inFlight.current = true;
    setSubmitting(true);
    setError(undefined);
    try {
      const receipt = await confirmCheckout(buyerId, body);
      sessionStorage.removeItem(storageKey);
      if (receipt.payment_method === "vnpay" && receipt.payment_url) {
        window.location.assign(receipt.payment_url);
      } else {
        navigate(`/checkout/${receipt.checkout_id}`, { replace: true });
      }
    } catch (failure) {
      const conflict = checkoutConflict(failure);
      if (conflict?.code === "confirmation_key_conflict") {
        const blocked: PendingConfirmation = { body, blocked: true };
        setPending(blocked);
        try {
          sessionStorage.setItem(storageKey, JSON.stringify(blocked));
        } catch {
          // The original request can still be recovered after a reload.
        }
      } else if (conflict) {
        try {
          sessionStorage.removeItem(storageKey);
          setPending(undefined);
          setOldPrices(conflict.code === "price_changed" ? body.items : []);
          setCart(conflict.cart);
          if (!conflict.cart) setCart(await fetchBuyerCart(buyerId));
        } catch {
          setError("Reload checkout to review your cart.");
          return;
        }
      } else if (failure instanceof AccountRequestError && failure.status === 422) {
        sessionStorage.removeItem(storageKey);
        setPending(undefined);
        setError("Check your delivery details and try again.");
        return;
      }
      setError(failure instanceof AccountRequestError ? failure.message : "Could not confirm the outcome. Retry this same confirmation.");
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!cart || !canCheckout(cart) || pending || inFlight.current) return;
    try {
      const body = {
        confirmation_key: crypto.randomUUID(),
        items: cart.groups.flatMap(({ items }) => items.map(({ product_id, quantity, unit_price_vnd }) => ({
          product_id, quantity, unit_price_vnd,
        }))),
        delivery,
        payment_method: paymentMethod,
        shipping_fees: cart.groups.map((group) => ({
          shop_id: group.shop.id, shipping_fee_vnd: group.cod_shipping_fee_vnd,
        })),
      };
      const next = { body };
      sessionStorage.setItem(storageKey, JSON.stringify(next));
      setPending(next);
      void submit(body);
    } catch {
      setError("Could not save your confirmation. Reload the page before trying again.");
    }
  }

  return (
    <form className="buyer-cart" aria-busy={loading || submitting} onSubmit={confirm}>
      <a href="/cart">Back to cart</a>
      {loading && <p role="status">Loading your cart...</p>}
      {error && <p className="notice" role="alert">{error}</p>}
      {submitting && <p role="status">Confirming your purchase...</p>}
      {pending?.blocked && <p>This confirmation key belongs to a different purchase. Keep this confirmation for review.</p>}
      {pending && !pending.blocked && !submitting && (
        <div className="notice">
          <p>You have a saved confirmation. Retry it to recover the purchase outcome.</p>
          {pending.body.delivery && <p>Delivery to {pending.body.delivery.recipient_name} · {[
            pending.body.delivery.address_line, pending.body.delivery.ward,
            pending.body.delivery.district, pending.body.delivery.province_code,
          ].join(", ")}.</p>}
          <button type="button" onClick={() => void submit(pending.body)}>Retry confirmation</button>
        </div>
      )}
      {!pending && cart && (cart.groups.length ? (
        <>
          <section className="cart-group">
            <h2>Payment method</h2>
            <div className="payment-choices">
              <label><input type="radio" name="payment_method" checked={paymentMethod === "cod"}
                onChange={() => setPaymentMethod("cod")} /> Cash on delivery (COD)</label>
              <label><input type="radio" name="payment_method" checked={paymentMethod === "vnpay"}
                onChange={() => setPaymentMethod("vnpay")} /> VNPay sandbox (test payment)</label>
            </div>
            <p className="muted">COD is collected at delivery. VNPay sandbox holds stock for 30 minutes and marks orders paid only after a verified gateway notification.</p>
          </section>
          <section className="cart-group delivery-details">
            <h2>Delivery details</h2>
            <p className="muted">Enter the address to attach to this checkout. Each shop order keeps this snapshot.</p>
            <div className="delivery-fields">
              <label>Recipient name<input name="recipient_name" required maxLength={120} autoComplete="name"
                value={delivery.recipient_name} onChange={(event) => setDeliveryField("recipient_name", event.target.value)} /></label>
              <label>Phone number<input name="recipient_phone" required maxLength={30} type="tel" autoComplete="tel"
                value={delivery.recipient_phone} onChange={(event) => setDeliveryField("recipient_phone", event.target.value)} /></label>
              <label className="delivery-wide">Street address<input name="address_line" required maxLength={250} autoComplete="street-address"
                value={delivery.address_line} onChange={(event) => setDeliveryField("address_line", event.target.value)} /></label>
              <label>Ward / commune<input name="ward" required maxLength={120}
                value={delivery.ward} onChange={(event) => setDeliveryField("ward", event.target.value)} /></label>
              <label>District<input name="district" required maxLength={120}
                value={delivery.district} onChange={(event) => setDeliveryField("district", event.target.value)} /></label>
              <label>Province / city code<input name="province_code" required maxLength={16} placeholder="HN"
                value={delivery.province_code} onChange={(event) => setDeliveryField("province_code", event.target.value)} /></label>
              <label className="delivery-wide">Delivery note (optional)<textarea name="delivery_note" maxLength={500} rows={2}
                value={delivery.delivery_note ?? ""} onChange={(event) => setDeliveryField("delivery_note", event.target.value)} /></label>
            </div>
          </section>
          {cart.groups.map(({ shop, items, subtotal_vnd, cod_shipping_fee_vnd, cod_total_vnd }) => (
            <section className="cart-group" key={shop.id}>
              <h2>{shop.name}</h2>
              <ul className="checkout-items">
                {items.map((item) => {
                  const previous = oldPrices.find((line) => line.product_id === item.product_id)?.unit_price_vnd;
                  return <li key={item.product_id}>
                    <strong>{item.name}</strong>
                    <span>{item.quantity} × {formatPrice(item.unit_price_vnd)}</span>
                    {previous && previous !== item.unit_price_vnd && <span>Previous unit price {formatPrice(previous)}</span>}
                    {item.availability !== "available" && <span className="stock out-of-stock">
                      {item.availability === "unavailable" ? "Product unavailable" : `Only ${item.available_quantity} in stock`}
                    </span>}
                  </li>;
                })}
              </ul>
              <p className="cart-subtotal">Shop subtotal <strong>{formatPrice(subtotal_vnd)}</strong></p>
              <p className="cart-subtotal">Shipping fee <strong>{formatPrice(cod_shipping_fee_vnd)}</strong></p>
              <p className="cart-subtotal">Due to this shop <strong>{formatPrice(cod_total_vnd)}</strong></p>
            </section>
          ))}
          <p className="cart-subtotal">{paymentMethod === "cod" ? "Total due on delivery" : "Total to pay at VNPay sandbox"}{" "}
            <strong>{formatPrice(cart.cod_total_vnd)}</strong></p>
          <div className="delivery-summary"><strong>Deliver to:</strong> {delivery.recipient_name || "Recipient"} · {delivery.recipient_phone || "Phone"} · {[
            delivery.address_line, delivery.ward, delivery.district, delivery.province_code,
          ].filter(Boolean).join(", ") || "Enter your address"}</div>
          {canCheckout(cart) ? <button className="checkout-action" type="submit">
            {paymentMethod === "cod" ? "Place COD order" : "Continue to VNPay sandbox"}
          </button>
            : <p>Update the unavailable items in your cart to continue.</p>}
        </>
      ) : <p>Your cart is empty. <a href="/catalog">Browse products</a>.</p>)}
    </form>
  );
}

function CheckoutReceipt({ buyerId, checkoutId }: { buyerId: string; checkoutId: string }) {
  const [receipt, setReceipt] = useState<Receipt>();
  const [error, setError] = useState<string>();
  useEffect(() => {
    let active = true;
    void fetchCheckoutReceipt(buyerId, checkoutId).then(
      (result) => { if (active) setReceipt(result); },
      (failure: unknown) => { if (active) setError(failure instanceof AccountRequestError ? failure.message : "Could not load your receipt."); },
    );
    return () => { active = false; };
  }, [buyerId, checkoutId]);

  useEffect(() => {
    if (!receipt || !("payment_method" in receipt) || receipt.payment_method !== "vnpay" ||
        receipt.intent_status !== "pending") return;
    const timer = window.setInterval(() => {
      void fetchCheckoutReceipt(buyerId, checkoutId).then(setReceipt, () => {});
    }, 4000);
    return () => window.clearInterval(timer);
  }, [buyerId, checkoutId, receipt]);

  if (error) return <p role="alert">{error} <a href={`/checkout/${checkoutId}`}>Reload receipt</a></p>;
  if (!receipt) return <p role="status">Loading your receipt...</p>;
  const cod = "payment_method" in receipt && receipt.payment_method === "cod";
  const online = "payment_method" in receipt && receipt.payment_method === "vnpay";
  return (
    <div className="buyer-cart">
      <p>Checkout #{receipt.checkout_id} · {new Date(receipt.confirmed_at).toLocaleString()}</p>
      {cod ? <p>Original COD total <strong>{formatPrice(receipt.amount_due_vnd)}</strong></p>
        : online ? <div><p>VNPay sandbox total <strong>{formatPrice(receipt.amount_vnd)}</strong></p>
          <p role="status">Payment: <strong>{receipt.intent_status.replace("_", " ")}</strong></p>
          {receipt.intent_status === "pending" && <><p>Waiting for VNPay confirmation. Stock is held until {new Date(receipt.expires_at).toLocaleString()}.</p>
            {receipt.payment_url && <a href={receipt.payment_url}>Open VNPay sandbox</a>}</>}
          {receipt.intent_status === "late_paid" && <p>The payment arrived after the reservation expired. An admin must reconcile its sandbox refund.</p>}
          {(["failed", "expired"] as string[]).includes(receipt.intent_status) && <p>Payment was not completed; reserved stock was released.</p>}
        </div> : "payment" in receipt && <p>Simulated payment <strong>{formatPrice(receipt.payment.amount_vnd)}</strong></p>}
      {receipt.delivery && <section className="cart-group">
        <h2>Delivery details</h2>
        <p><strong>{receipt.delivery.recipient_name}</strong> · {receipt.delivery.recipient_phone}</p>
        <p>{[receipt.delivery.address_line, receipt.delivery.ward, receipt.delivery.district,
          receipt.delivery.province_code].join(", ")}</p>
        {receipt.delivery.delivery_note && <p>Note: {receipt.delivery.delivery_note}</p>}
      </section>}
      {receipt.orders.map((order) => (
        <section className="cart-group" key={order.shop_order_id}>
          <h2><a href={`/orders/${order.shop_order_id}`}>Order #{order.shop_order_id}</a></h2>
          <p>Shop #{order.shop_id}</p>
          <ul className="checkout-items">
            {order.items.map((item) => <li key={item.product_id}>
              <strong>{item.purchased_name}</strong>
              <span>{item.quantity} × {formatPrice(item.unit_price_vnd)}</span>
              <span>{formatPrice(item.line_total_vnd)}</span>
            </li>)}
          </ul>
          {cod && "amount_due_vnd" in order ? <>
            <p>Status: <strong>{order.status}</strong> · Collection: {order.collection_status}</p>
            <p className="cart-subtotal">Items <strong>{formatPrice(order.items_subtotal_vnd)}</strong></p>
            <p className="cart-subtotal">Shipping <strong>{formatPrice(order.shipping_fee_vnd)}</strong></p>
            <p className="cart-subtotal">{order.collection_status === "voided" ? "Original shop total (voided)" : "Due to shop"}{" "}
              <strong>{formatPrice(order.amount_due_vnd)}</strong></p>
          </> : "amount_vnd" in order ? <>
            <p>Status: <strong>{order.status}</strong></p>
            <p className="cart-subtotal">Items <strong>{formatPrice(order.items_subtotal_vnd)}</strong></p>
            <p className="cart-subtotal">Shipping <strong>{formatPrice(order.shipping_fee_vnd)}</strong></p>
            <p className="cart-subtotal">Shop total <strong>{formatPrice(order.amount_vnd)}</strong></p>
          </> : "allocation_vnd" in order &&
            <p className="cart-subtotal">Shop payment <strong>{formatPrice(order.allocation_vnd)}</strong></p>}
        </section>
      ))}
      <a href="/catalog">Continue shopping</a>
    </div>
  );
}
