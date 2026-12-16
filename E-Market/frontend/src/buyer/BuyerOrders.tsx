import { useEffect, useState } from "react";
import { AccountRequestError } from "../api/accounts";
import { cancelBuyerOrder, confirmBuyerReceipt, fetchBuyerOrder, fetchBuyerOrders, type BuyerOrderDetail, type BuyerOrderPage,
  type BuyerOrderSummary } from "../api/orders";
import type { AccountState } from "./BuyerAccount";
import { OrderReviews } from "./OrderReviews";
import { OrderCases } from "./OrderCases";
import { PageTitle, formatPrice } from "./catalogDisplay";

const statuses: Record<BuyerOrderSummary["status"], string> = {
  awaiting_payment: "Awaiting VNPay payment", paid: "Paid", placed: "Placed (COD)", confirmed: "Confirmed", shipping: "Shipped",
  completed: "Delivered", delivered: "Delivered", cancelled: "Cancelled",
};

export function BuyerOrders({ account, orderId, beforeOrderId }: {
  account: AccountState;
  orderId?: string;
  beforeOrderId: string | null;
}) {
  useEffect(() => {
    function revalidateRestoredPage(event: PageTransitionEvent) {
      if (event.persisted) window.location.reload();
    }
    window.addEventListener("pageshow", revalidateRestoredPage);
    return () => window.removeEventListener("pageshow", revalidateRestoredPage);
  }, []);

  return (
    <>
      <PageTitle icon="receipt" title={orderId ? `Order #${orderId}` : "My orders"} subtitle={orderId ? undefined : "Track each shop order, delivery, and COD collection."} />
      {account.status === "loading" && <p role="status">Loading your session...</p>}
      {account.status === "guest" && <p><a href="/sign-in">Sign in</a> to view your orders.</p>}
      {account.status === "error" && <p role="alert">Could not load your session. Reload the page to try again.</p>}
      {account.status === "signed_in" && (orderId
        ? <OrderDetail key={`${account.buyer.id}:${orderId}`} buyerId={account.buyer.id} orderId={orderId} />
        : <OrderHistory key={account.buyer.id} buyerId={account.buyer.id} beforeOrderId={beforeOrderId} />)}
    </>
  );
}

function OrderHistory({ buyerId, beforeOrderId }: { buyerId: string; beforeOrderId: string | null }) {
  const [page, setPage] = useState<BuyerOrderPage>();
  const [error, setError] = useState<string>();
  useEffect(() => {
    let active = true;
    void fetchBuyerOrders(buyerId, beforeOrderId).then(
      (result) => { if (active) setPage(result); },
      (failure: unknown) => { if (active) setError(failure instanceof AccountRequestError ? failure.message : "Could not load your orders."); },
    );
    return () => { active = false; };
  }, [buyerId, beforeOrderId]);

  if (error) return <div className="notice" role="alert"><p>{error}</p>
    {beforeOrderId && <a href="/orders">Go to newest orders</a>}
    <button type="button" onClick={() => window.location.reload()}>Reload orders</button>
  </div>;
  if (!page) return <p role="status">Loading your orders...</p>;

  return (
    <>
      {page.items.length ? (
        <ul className="buyer-cart order-list">
          {page.items.map((order) => (
            <li className="cart-group order-list-row" key={order.order_id}>
              <div>
                <h2><a href={`/orders/${order.order_id}`}>Order #{order.order_id}</a></h2>
                <p>{order.shop.name} · <OrderDate value={order.placed_at} /></p>
              </div>
              <div>
                <p className="order-status"><span className={`badge badge-${order.status}`}>{statuses[order.status]}</span></p>
                <p>{order.cod_payment ? (order.cod_payment.collection_status === "voided" ? "COD voided" :
                  `${formatPrice(order.cod_payment.amount_due_vnd)} · ${order.cod_payment.collection_status === "collected" ? "COD collected" : "COD due"}`) :
                  order.allocation ? `${formatPrice(order.allocation.amount_vnd)}${order.allocation.reversed_at ? " · Refunded" : ""}` :
                    order.payment_method === "vnpay" ? "Awaiting VNPay payment" : null}</p>
              </div>
            </li>
          ))}
        </ul>
      ) : beforeOrderId ? <p>No more orders.</p> : <p>You have no orders yet. <a href="/catalog">Browse products</a>.</p>}
      {(beforeOrderId || page.next_before_order_id) && (
        <nav className="pagination" aria-label="Order history pages">
          {beforeOrderId && <a href="/orders">Newest orders</a>}
          {page.next_before_order_id && <a href={`/orders?before_order_id=${page.next_before_order_id}`}>Older orders</a>}
        </nav>
      )}
    </>
  );
}

function OrderDetail({ buyerId, orderId }: { buyerId: string; orderId: string }) {
  const [order, setOrder] = useState<BuyerOrderDetail>();
  const [error, setError] = useState<string>();
  const [asking, setAsking] = useState(false);
  const [askingReceipt, setAskingReceipt] = useState(false);
  const [pending, setPending] = useState(true);
  const [cancelling, setCancelling] = useState(false);
  const [confirmingReceipt, setConfirmingReceipt] = useState(false);
  const shippingCod = order?.payment_method === "cod" && order.status === "shipping";
  const shippingPrepaid = order?.payment_method === "vnpay" && order.status === "shipping";
  const canConfirmReceipt = shippingPrepaid || (shippingCod && order.cod_payment?.collection_status === "collected");
  const waitingForCollection = shippingCod && order.cod_payment?.collection_status === "pending_collection";

  useEffect(() => {
    let active = true;
    void fetchBuyerOrder(buyerId, orderId).then(
      (result) => { if (active) setOrder(result); },
      (failure: unknown) => { if (active) setError(failure instanceof AccountRequestError ? failure.message : "Could not load your order."); },
    ).finally(() => { if (active) setPending(false); });
    return () => { active = false; };
  }, [buyerId, orderId]);

  useEffect(() => {
    if (!waitingForCollection || pending) return;
    let active = true;
    let checking = false;
    async function checkCollection() {
      if (checking || document.hidden) return;
      checking = true;
      try {
        const updated = await fetchBuyerOrder(buyerId, orderId);
        if (active) setOrder(updated);
      } catch {
        // Keep the last known state until a refresh succeeds.
      } finally {
        checking = false;
      }
    }
    const timer = window.setInterval(checkCollection, 5000);
    document.addEventListener("visibilitychange", checkCollection);
    return () => {
      active = false;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", checkCollection);
    };
  }, [buyerId, orderId, waitingForCollection, pending]);

  async function refresh(conflict?: string) {
    setError(conflict);
    setAsking(false);
    setAskingReceipt(false);
    setPending(true);
    try {
      setOrder(await fetchBuyerOrder(buyerId, orderId));
    } catch (failure) {
      setOrder(undefined);
      const detail = failure instanceof AccountRequestError ? failure.message : "Could not refresh your order.";
      setError(conflict ? `${conflict} ${detail}` : detail);
    } finally {
      setPending(false);
    }
  }

  async function cancelOrder() {
    if (pending || cancelling) return;
    setAsking(false);
    setError(undefined);
    setCancelling(true);
    try {
      setOrder(await cancelBuyerOrder(buyerId, orderId));
    } catch (failure) {
      if (failure instanceof AccountRequestError && failure.status < 500) {
        if (failure.status === 409) await refresh(failure.message);
        else {
          if (failure.status === 401 || failure.status === 404) setOrder(undefined);
          setError(failure.message);
        }
      } else {
        setError("Could not confirm the cancellation. Refresh the order or retry cancellation.");
      }
    } finally {
      setCancelling(false);
    }
  }

  async function confirmReceipt() {
    if (!canConfirmReceipt || pending || confirmingReceipt) return;
    setAskingReceipt(false);
    setError(undefined);
    setConfirmingReceipt(true);
    try {
      setOrder(await confirmBuyerReceipt(buyerId, orderId));
    } catch (failure) {
      if (failure instanceof AccountRequestError && failure.status === 409) await refresh(failure.message);
      else setError("Could not confirm delivery. Refresh the order or retry confirmation.");
    } finally {
      setConfirmingReceipt(false);
    }
  }

  const busy = pending || cancelling || confirmingReceipt;
  return (
    <div className="buyer-cart" aria-busy={busy}>
      <div className="order-actions">
        <a href="/orders">Back to my orders</a>
        <button className="account-secondary" type="button" disabled={busy} onClick={() => void refresh()}>Refresh order</button>
      </div>
      {!order && pending && <p role="status">Loading your order...</p>}
      {cancelling && <p role="status">Cancelling your order...</p>}
      {confirmingReceipt && <p role="status">Confirming delivery...</p>}
      {error && <p className="notice" role="alert">{error}</p>}
      {order && (
        <>
          <section className="cart-group order-detail">
            <h2>{order.shop.name}</h2>
            <p className="order-status" role="status"><span className={`badge badge-${order.status}`}>{statuses[order.status]}</span></p>
            <dl className="product-facts">
              <div><dt>Placed</dt><dd><OrderDate value={order.placed_at} /></dd></div>
              {order.confirmed_at && <div><dt>Confirmed by shop</dt><dd><OrderDate value={order.confirmed_at} /></dd></div>}
              {order.dispatched_at && <div><dt>Dispatched</dt><dd><OrderDate value={order.dispatched_at} /></dd></div>}
              {order.delivered_at && <div><dt>Delivered</dt><dd><OrderDate value={order.delivered_at} /></dd></div>}
              {order.cancelled_at && <div><dt>Cancelled</dt><dd><OrderDate value={order.cancelled_at} /></dd></div>}
              {order.cod_payment ? <>
                <div><dt>Items</dt><dd>{formatPrice(order.cod_payment.items_subtotal_vnd)}</dd></div>
                <div><dt>Shipping</dt><dd>{formatPrice(order.cod_payment.shipping_fee_vnd)}</dd></div>
                <div><dt>{order.cod_payment.collection_status === "voided" ? "Original COD amount" :
                  order.cod_payment.collection_status === "collected" ? "COD collected" : "COD due"}</dt>
                  <dd>{formatPrice(order.cod_payment.amount_due_vnd)}</dd></div>
                <div><dt>Collection</dt><dd>{order.cod_payment.collection_status}</dd></div>
                {order.cod_payment.collected_at && <div><dt>COD collected</dt><dd><OrderDate value={order.cod_payment.collected_at} /></dd></div>}
              </> : order.allocation && <>
                <div><dt>{order.payment_method === "vnpay" ? "VNPay sandbox payment" : "Simulated payment"}</dt>
                  <dd>{formatPrice(order.allocation.amount_vnd)}</dd></div>
                {order.allocation.reversed_at && <div><dt>{order.payment_method === "vnpay" ? "Sandbox refund confirmed" : "Payment reversed"}</dt>
                  <dd><OrderDate value={order.allocation.reversed_at} /></dd></div>}
                {order.payment_method === "vnpay" && order.status === "cancelled" && !order.allocation.reversed_at &&
                  <div><dt>Refund</dt><dd>Pending admin reconciliation</dd></div>}
              </>}
            </dl>
            {order.delivery && <div className="delivery-summary">
              <strong>Deliver to:</strong> {order.delivery.recipient_name} · {order.delivery.recipient_phone}<br />
              {[order.delivery.address_line, order.delivery.ward, order.delivery.district,
                order.delivery.province_code].join(", ")}
              {order.delivery.delivery_note && <p>Note: {order.delivery.delivery_note}</p>}
            </div>}
            {order.carrier_name && order.tracking_number && <p>Carrier: <strong>{order.carrier_name}</strong> · Tracking: <strong>{order.tracking_number}</strong></p>}
            <ul className="checkout-items">
              {order.items.map((item) => <li key={item.product_id}>
                <strong>{item.purchased_name}</strong>
                <span>{item.quantity} × {formatPrice(item.unit_price_vnd)}</span>
                <span>{formatPrice(item.line_total_vnd)}</span>
              </li>)}
            </ul>
            <a href={`/checkout/${order.checkout_id}`}>Original checkout receipt</a>
          </section>
          {["paid", "placed", "confirmed"].includes(order.status) && !order.dispatched_at && (asking ? (
            <div className="notice">
              <p>Cancel this order from {order.shop.name}?</p>
              <div className="order-actions">
                <button type="button" disabled={busy} onClick={() => void cancelOrder()}>Confirm cancellation</button>
                <button type="button" onClick={() => setAsking(false)}>Keep order</button>
              </div>
            </div>
          ) : <button className="checkout-action" type="button" disabled={busy} onClick={() => setAsking(true)}>Cancel order</button>)}
          {waitingForCollection && <p role="status" className="muted">
            Waiting for the seller to record your COD payment. You can confirm receipt once payment is recorded.
          </p>}
          {(shippingCod || shippingPrepaid) && (askingReceipt && canConfirmReceipt ? (
            <div className="notice">
              <p>Confirm that you received this order from {order.shop.name}?</p>
              <div className="order-actions">
                <button type="button" disabled={busy} onClick={() => void confirmReceipt()}>Yes, I received it</button>
                <button type="button" onClick={() => setAskingReceipt(false)}>Not yet</button>
              </div>
            </div>
          ) : <button className="checkout-action" type="button" disabled={busy || !canConfirmReceipt}
            onClick={() => setAskingReceipt(true)}>Confirm receipt</button>)}
          {(order.status === "completed" || order.status === "delivered") && <OrderReviews buyerId={buyerId} order={order} />}
          <OrderCases userId={buyerId} order={order} />
        </>
      )}
    </div>
  );
}

function OrderDate({ value }: { value: string }) {
  return <time dateTime={value}>{new Date(value).toLocaleString()}</time>;
}
