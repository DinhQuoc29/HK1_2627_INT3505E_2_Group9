import { useCallback } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, api, type CheckoutResult, type Order, type OrderStatus } from '../../shared/api/client'
import { BuyerStoreLayout } from '../../shared/layout/BuyerStoreLayout'
import { StoreIcon } from '../../shared/layout/StoreIcon'
import { orderDate, orderMoney } from '../../shared/orders/orderUi'
import { BuyerLoading, BuyerRequestError } from '../BuyerFeedback'
import { buyerErrorMessage, useBuyerRequest } from '../useBuyerRequest'

export default function BuyerCheckoutResultPage() {
  const { checkoutId = '' } = useParams()
  return (
    <BuyerStoreLayout storefront>
      <div className="min-h-full bg-[#f8f9ff]">
        <div className="mx-auto max-w-7xl space-y-6 px-4 py-7 sm:px-6 sm:py-10 lg:px-8">
          <ReceiptLoader key={checkoutId} id={checkoutId} />
        </div>
      </div>
    </BuyerStoreLayout>
  )
}

function ReceiptLoader({ id }: { id: string }) {
  const load = useCallback(() => api.checkoutResult(id), [id])
  const { state, retry } = useBuyerRequest(load)
  if (state.status === 'loading') return <BuyerLoading label="Đang tải kết quả thanh toán…" />
  if (state.status === 'error') {
    const unavailable = state.error instanceof ApiError && [403, 404, 422].includes(state.error.status)
    return <BuyerRequestError message={buyerErrorMessage(state.error, 'Không tải được kết quả thanh toán.')} retry={unavailable ? undefined : retry} />
  }
  return <Receipt result={state.data} />
}

function Receipt({ result }: { result: CheckoutResult }) {
  const { payment, orders } = result
  const allocations = new Map(payment.allocations.map((allocation) => [allocation.order_id, allocation]))
  const shipping = orders[0]?.shipping
  const date = new Date(result.created_at)

  return (
    <div className="space-y-6">
      <nav aria-label="Đường dẫn" className="flex flex-wrap items-center gap-2 text-sm text-[#5b403b]">
        <Link to="/orders" className="inline-flex min-h-8 items-center gap-2 rounded-sm transition hover:text-[#b32007]">
          <StoreIcon name="arrow" className="size-4 rotate-180" />
          Đơn mua
        </Link>
        <span aria-hidden="true" className="text-[#e4beb7]">/</span>
        <span className="font-semibold text-[#121c2a]">Kết quả thanh toán</span>
      </nav>

      <PaymentStatusHero result={result} />

      <div className="grid min-w-0 items-start gap-5 lg:grid-cols-[minmax(0,1.5fr)_minmax(19rem,0.85fr)]">
        <section aria-labelledby="checkout-orders-title" className="min-w-0 space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.12em] text-[#b32007]">Đơn hàng</p>
              <h2 id="checkout-orders-title" className="mt-1 text-xl font-semibold text-[#121c2a]">Đơn hàng theo shop</h2>
            </div>
            <span className="rounded-full bg-white px-3 py-1 text-xs font-semibold text-[#5b403b] shadow-sm">{orders.length} đơn hàng</span>
          </div>

          {orders.length ? orders.map((order) => (
            <OrderReceipt key={order.id} order={order} allocation={allocations.get(order.id)} />
          )) : (
            <div className="rounded-2xl bg-white p-5 text-sm leading-6 text-[#5b403b] shadow-sm">
              Chưa có đơn hàng trong kết quả này.
            </div>
          )}
        </section>

        <aside className="min-w-0 space-y-5 lg:sticky lg:top-24">
          <section className="rounded-2xl bg-white p-5 shadow-md sm:p-6" aria-labelledby="payment-summary-title">
            <div className="mb-5 flex items-center gap-3">
              <div className="grid size-10 place-items-center rounded-xl bg-[#ffdad3] text-[#b32007]">
                <StoreIcon name="wallet" className="size-5" />
              </div>
              <h2 id="payment-summary-title" className="text-lg font-semibold text-[#121c2a]">Thông tin thanh toán</h2>
            </div>
            <dl className="space-y-4 text-sm">
              <div>
                <dt className="text-xs text-[#5b403b]">Mã lượt mua</dt>
                <dd className="mt-1 break-all font-medium text-[#121c2a]">{result.id}</dd>
              </div>
              <div>
                <dt className="text-xs text-[#5b403b]">Mã thanh toán</dt>
                <dd className="mt-1 break-all font-medium text-[#121c2a]">{payment.id}</dd>
              </div>
              <div className="flex justify-between gap-3 border-t border-[#e6eeff] pt-4">
                <dt className="text-[#5b403b]">Tổng đơn hàng</dt>
                <dd className="font-semibold tabular-nums text-[#121c2a]">{orderMoney.format(result.total_amount)}</dd>
              </div>
              {payment.status === 'succeeded' && (
                <div className="flex justify-between gap-3">
                  <dt className="text-[#5b403b]">Đã thanh toán mô phỏng</dt>
                  <dd className="font-semibold tabular-nums text-[#006947]">{orderMoney.format(payment.amount)}</dd>
                </div>
              )}
              <div>
                <dt className="text-xs text-[#5b403b]">Ngày xác nhận</dt>
                <dd className="mt-1 font-medium text-[#121c2a]">
                  <time dateTime={result.created_at}>{orderDate.format(date)}</time>
                </dd>
              </div>
            </dl>
            <p className="mt-5 rounded-xl bg-[#eff4ff] p-3 text-xs leading-5 text-[#5b403b]">
              Đây là giao dịch mô phỏng của E-Market, không trừ tiền thật.
            </p>
          </section>

          {shipping && <ShippingSummary shipping={shipping} />}
        </aside>
      </div>

      <div className="flex flex-wrap gap-3">
        <Link to="/orders" className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-gradient-to-br from-[#d73b20] to-[#b32007] px-5 py-2 text-sm font-semibold text-white shadow-sm transition hover:brightness-95">
          Xem đơn mua
          <StoreIcon name="arrow" className="size-4" />
        </Link>
        <Link to="/products" className="inline-flex min-h-11 items-center justify-center rounded-lg border border-[#d9e3f6] bg-white px-5 py-2 text-sm font-semibold text-[#5b403b] transition hover:border-[#b32007] hover:text-[#b32007]">
          Tiếp tục mua sắm
        </Link>
      </div>
    </div>
  )
}

function PaymentStatusHero({ result }: { result: CheckoutResult }) {
  const states = {
    pending: {
      title: 'Đơn hàng đang được xử lý',
      description: 'Hệ thống đang chờ kết quả xác nhận thanh toán.',
      icon: 'watch' as const,
      style: 'bg-[#eff4ff] text-[#273d62]',
    },
    succeeded: {
      title: 'Mua hàng thành công!',
      description: 'Giao dịch mô phỏng đã được xác nhận. Đơn hàng của bạn đang được xử lý.',
      icon: 'check' as const,
      style: 'bg-[#effbf4] text-[#005236]',
    },
    failed: {
      title: 'Thanh toán chưa thành công',
      description: 'Đơn hàng chưa được xác nhận thanh toán. Hãy kiểm tra lại trạng thái đơn.',
      icon: 'minus' as const,
      style: 'bg-[#fff5f2] text-[#8e1200]',
    },
    cancelled: {
      title: 'Thanh toán đã bị hủy',
      description: 'Giao dịch này đã bị hủy.',
      icon: 'minus' as const,
      style: 'bg-[#fff5f2] text-[#8e1200]',
    },
  }
  const view = states[result.payment.status]

  return (
    <section className="flex flex-col justify-between gap-5 rounded-2xl bg-white p-5 shadow-sm sm:flex-row sm:items-center sm:p-7" aria-live="polite">
      <div className="flex min-w-0 items-start gap-4">
        <div className={'grid size-14 shrink-0 place-items-center rounded-full ' + view.style}>
          <StoreIcon name={view.icon} className="size-7" />
        </div>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-bold tracking-tight text-[#121c2a] sm:text-3xl">{view.title}</h1>
            <PaymentBadge status={result.payment.status} />
          </div>
          <p className="mt-2 text-sm leading-6 text-[#5b403b]">{view.description}</p>
        </div>
      </div>
      <div className="shrink-0 rounded-xl bg-[#f8f9ff] px-4 py-3 sm:text-right">
        <p className="text-xs text-[#5b403b]">Tổng thanh toán</p>
        <p className="mt-1 text-xl font-bold tabular-nums text-[#b32007]">{orderMoney.format(result.total_amount)}</p>
      </div>
    </section>
  )
}

function OrderReceipt({ order, allocation }: {
  order: Order
  allocation: CheckoutResult['payment']['allocations'][number] | undefined
}) {
  const allocationLabel = allocation
    ? allocation.status === 'refunded' ? 'Đã hoàn cho đơn này' : 'Thanh toán cho đơn này'
    : 'Tổng đơn'

  return (
    <article className="overflow-hidden rounded-2xl bg-white shadow-sm">
      <header className="flex flex-wrap items-center justify-between gap-3 bg-[#eff4ff]/80 px-4 py-4 sm:px-6">
        <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
          <div className="flex min-w-0 items-center gap-2">
            <StoreIcon name="store" className="size-[18px] text-[#b32007]" />
            <h3 className="min-w-0 break-words font-semibold text-[#121c2a]">{order.shop.name}</h3>
          </div>
          <span aria-hidden="true" className="hidden text-[#e4beb7] sm:inline">•</span>
          <span className="font-mono text-xs font-semibold text-[#5b403b]">#{order.id.replaceAll('-', '').slice(0, 8).toUpperCase()}</span>
        </div>
        <OrderStatusBadge status={order.status} />
      </header>

      <div className="p-4 sm:px-6 sm:py-5">
        <ul className="divide-y divide-[#e6eeff]">
          {order.items.map((item) => (
            <li key={item.id} className="flex flex-wrap items-start justify-between gap-3 py-3 first:pt-0 last:pb-0">
              <div className="min-w-0 flex-1">
                <p className="break-words font-semibold text-[#121c2a]">{item.product_name}</p>
                <p className="mt-1 text-sm text-[#5b403b]">{item.quantity} × {orderMoney.format(item.unit_price)}</p>
              </div>
              <span className="shrink-0 font-semibold tabular-nums text-[#121c2a]">{orderMoney.format(item.line_total)}</span>
            </li>
          ))}
        </ul>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-[#e6eeff] pt-4">
          <div>
            <p className="text-xs text-[#5b403b]">{allocationLabel}</p>
            <p className="mt-1 text-lg font-bold tabular-nums text-[#b32007]">
              {orderMoney.format(allocation?.amount ?? order.total_amount)}
            </p>
          </div>
          <Link to={'/orders/' + order.id} className="inline-flex min-h-10 items-center gap-2 rounded-lg px-3 text-sm font-semibold text-[#b32007] transition hover:bg-[#fff2ef]">
            Chi tiết đơn
            <StoreIcon name="arrow" className="size-4" />
          </Link>
        </div>
      </div>
    </article>
  )
}

function ShippingSummary({ shipping }: { shipping: Order['shipping'] }) {
  return (
    <section className="rounded-2xl bg-white p-5 shadow-sm sm:p-6" aria-labelledby="shipping-summary-title">
      <div className="mb-4 flex items-center gap-3">
        <div className="grid size-10 place-items-center rounded-xl bg-[#ffdad3] text-[#b32007]">
          <StoreIcon name="pin" className="size-5" />
        </div>
        <h2 id="shipping-summary-title" className="text-lg font-semibold text-[#121c2a]">Thông tin nhận hàng</h2>
      </div>
      <p className="font-semibold text-[#121c2a]">{shipping.name}</p>
      <p className="mt-1 text-sm text-[#5b403b]">{shipping.phone}</p>
      <p className="mt-2 break-words text-sm leading-6 text-[#5b403b]">{shipping.address}</p>
    </section>
  )
}

function PaymentBadge({ status }: { status: CheckoutResult['payment']['status'] }) {
  const labels = {
    pending: { text: 'Đang xử lý', styles: 'bg-[#eff4ff] text-[#273d62]' },
    succeeded: { text: 'Thành công', styles: 'bg-[#6ffbbe]/70 text-[#005236]' },
    failed: { text: 'Thất bại', styles: 'bg-[#ffdad6] text-[#93000a]' },
    cancelled: { text: 'Đã hủy', styles: 'bg-[#ffdad6] text-[#93000a]' },
  }
  const view = labels[status]
  return <span className={'inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ' + view.styles}>
    <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />
    {view.text}
  </span>
}

function OrderStatusBadge({ status }: { status: OrderStatus }) {
  const labels: Record<OrderStatus, { text: string; styles: string }> = {
    pending_payment: { text: 'Chờ thanh toán', styles: 'bg-[#ffdad3] text-[#8e1200]' },
    paid: { text: 'Chờ giao', styles: 'bg-[#ffdad3] text-[#8e1200]' },
    shipping: { text: 'Đang giao', styles: 'bg-[#dfe9fc] text-[#273d62]' },
    completed: { text: 'Đã giao', styles: 'bg-[#6ffbbe]/70 text-[#005236]' },
    cancelled: { text: 'Đã hủy', styles: 'bg-[#ffdad6] text-[#93000a]' },
  }
  const view = labels[status]
  return <span className={'inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ' + view.styles}>
    <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />
    {view.text}
  </span>
}