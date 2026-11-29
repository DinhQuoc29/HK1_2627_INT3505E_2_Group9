import { useCallback, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { ApiError, api, type Order } from '../../shared/api/client'
import { Alert } from '../../shared/auth/components/ui'
import { BuyerStoreLayout } from '../../shared/layout/BuyerStoreLayout'
import { StoreIcon } from '../../shared/layout/StoreIcon'
import { orderDate, orderMoney } from '../../shared/orders/orderUi'
import { BuyerLoading, BuyerRequestError } from '../BuyerFeedback'
import { buyerErrorMessage, useBuyerRequest } from '../useBuyerRequest'

const panel = 'min-w-0 rounded-2xl bg-white p-5 shadow-sm sm:p-6'
const secondaryAction = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-[#eff4ff] px-4 py-2 text-sm font-semibold text-[#b32007] transition hover:bg-[#e6eeff] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#b32007] disabled:cursor-not-allowed disabled:opacity-50'
const dangerAction = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-[#b32007] px-4 py-2 text-sm font-semibold text-white transition hover:bg-[#d73b20] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#b32007] disabled:cursor-not-allowed disabled:opacity-50'

export default function BuyerOrderDetailPage() {
  const { orderId = '' } = useParams()
  const { search } = useLocation()

  return (
    <BuyerStoreLayout storefront>
      <div className="min-h-full bg-[#f8f9ff]">
        <div className="mx-auto max-w-7xl space-y-5 px-4 py-7 sm:px-6 sm:py-10 lg:px-8">
          <OrderLoader key={orderId} id={orderId} listSearch={search} />
        </div>
      </div>
    </BuyerStoreLayout>
  )
}

function OrderLoader({ id, listSearch }: { id: string; listSearch: string }) {
  const load = useCallback(() => api.order(id), [id])
  const { state, retry } = useBuyerRequest(load)

  if (state.status === 'loading') return <BuyerLoading label="Đang tải chi tiết đơn hàng…" />
  if (state.status === 'error') {
    const unavailable = state.error instanceof ApiError && [403, 404, 422].includes(state.error.status)
    return <BuyerRequestError message={buyerErrorMessage(state.error, 'Không tải được chi tiết đơn hàng.')} retry={unavailable ? undefined : retry} />
  }
  return <BuyerOrder key={state.data.id} initial={state.data} listSearch={listSearch} />
}

function BuyerOrder({ initial, listSearch }: { initial: Order; listSearch: string }) {
  const navigate = useNavigate()
  const [order, setOrder] = useState(initial)
  const [confirming, setConfirming] = useState(false)
  const [saving, setSaving] = useState(false)
  const [reordering, setReordering] = useState(false)
  const [message, setMessage] = useState<{ tone: 'success' | 'error'; text: string }>()

  const canCancel = order.status === 'pending_payment' || order.status === 'paid'
  const shortId = order.id.replaceAll('-', '').slice(0, 8).toUpperCase()

  function applyCancellation(updated: Order) {
    setOrder(updated)
    setConfirming(false)
    setMessage({ tone: 'success', text: 'Đơn hàng đã được hủy.' })
  }

  async function cancel() {
    if (saving || !canCancel) return
    setSaving(true)
    setMessage(undefined)
    try {
      applyCancellation(await api.cancelOrder(order.id))
    } catch (error) {
      if (error instanceof ApiError && (error.slug === 'invalid-order-transition' || error.status === 0 || error.status >= 500)) {
        const latest = await api.order(order.id).catch(() => null)
        if (latest?.status === 'cancelled') {
          applyCancellation(latest)
          return
        }
        if (latest) {
          setOrder(latest)
          setConfirming(false)
        }
      }
      setMessage({ tone: 'error', text: buyerErrorMessage(error, 'Không thể hủy đơn. Hãy thử lại.') })
    } finally {
      setSaving(false)
    }
  }

  async function buyAgain() {
    if (reordering) return
    setReordering(true)
    setMessage(undefined)
    const failed: string[] = []
    let added = 0
    try {
      for (const item of order.items) {
        try {
          await api.addCartItem(item.product_id, item.quantity)
          added += 1
        } catch {
          failed.push(item.product_name)
        }
      }
      if (failed.length === 0) {
        navigate('/cart')
      } else {
        const summary = added
          ? 'Đã thêm ' + added + ' sản phẩm vào giỏ. Không thêm được: ' + failed.join(', ') + '.'
          : 'Không thể thêm sản phẩm của đơn này vào giỏ. Có thể sản phẩm đã ngừng bán hoặc hết hàng.'
        setMessage({ tone: 'error', text: summary })
      }
    } finally {
      setReordering(false)
    }
  }

  return (
    <div className="space-y-5">
      <nav aria-label="Đường dẫn" className="flex flex-wrap items-center gap-2 text-sm text-[#5b403b]">
        <Link to={'/orders' + listSearch} className="inline-flex items-center gap-2 rounded-sm transition hover:text-[#b32007]">
          <StoreIcon name="arrow" className="size-4 rotate-180" />
          Đơn mua
        </Link>
        <span aria-hidden="true" className="text-[#e4beb7]">/</span>
        <span className="font-semibold text-[#121c2a]">#{shortId}</span>
      </nav>

      {message && <Alert tone={message.tone}>{message.text}</Alert>}

      <section className={panel} aria-label="Thông tin đơn hàng">
        <div className="flex flex-col justify-between gap-5 sm:flex-row sm:items-center">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="break-words text-2xl font-bold tracking-tight text-[#121c2a] sm:text-3xl">
                Đơn hàng #{shortId}
              </h1>
              <BuyerOrderBadge status={order.status} />
            </div>
            <p className="mt-2 flex flex-wrap items-center gap-2 text-sm text-[#5b403b]">
              <StoreIcon name="watch" className="size-4" />
              <span>Ngày đặt hàng: <time dateTime={order.created_at}>{orderDate.format(new Date(order.created_at))}</time></span>
            </p>
          </div>

          <div className="flex shrink-0 flex-wrap gap-2">
            {canCancel && (
              <button type="button" className={secondaryAction} onClick={() => { setMessage(undefined); setConfirming(true) }}>
                <StoreIcon name="minus" className="size-4" />
                Hủy đơn hàng
              </button>
            )}
            <button type="button" className={dangerAction} disabled={reordering} onClick={() => void buyAgain()}>
              <StoreIcon name="cart" className="size-4" />
              {reordering ? 'Đang thêm…' : 'Mua lại'}
            </button>
          </div>
        </div>

        {order.status === 'cancelled' && (
          <div className="mt-5 rounded-xl bg-[#ffdad6]/60 p-4 text-sm leading-6 text-[#93000a]">
            <p>{order.cancelled_by === 'seller' ? 'Gian hàng đã hủy đơn.' : 'Người mua đã hủy đơn.'}</p>
            {(order.refunded_amount ?? 0) > 0 && (
              <p>Đã hoàn mô phỏng <strong>{orderMoney.format(order.refunded_amount ?? 0)}</strong>.</p>
            )}
          </div>
        )}

        {canCancel && confirming && (
          <section aria-labelledby="confirm-order-cancellation" className="mt-5 space-y-3 rounded-xl border border-[#f0c0b7] bg-[#fff5f2] p-4 text-sm text-[#3f0400]">
            <h2 id="confirm-order-cancellation" className="font-semibold">Hủy đơn của {order.shop.name}?</h2>
            <p>{order.status === 'paid'
              ? 'Bạn sẽ được hoàn mô phỏng ' + orderMoney.format(order.total_amount) + ' cho đơn này.'
              : 'Đơn chưa thanh toán sẽ được hủy.'}</p>
            <div className="flex flex-wrap gap-2">
              <button type="button" className={dangerAction} disabled={saving} onClick={() => void cancel()}>
                {saving ? 'Đang hủy…' : 'Xác nhận hủy đơn'}
              </button>
              <button type="button" className={secondaryAction} disabled={saving} onClick={() => setConfirming(false)}>Giữ đơn</button>
            </div>
          </section>
        )}
      </section>

      <OrderProgress order={order} />

      <div className="grid min-w-0 items-start gap-5 lg:grid-cols-[minmax(0,1.55fr)_minmax(19rem,1fr)]">
        <div className="min-w-0 space-y-5">
          <section className={panel} aria-labelledby="ordered-products">
            <div className="mb-5 flex items-center gap-3 rounded-xl bg-[#eff4ff] px-4 py-3">
              <StoreIcon name="store" className="size-5 text-[#b32007]" />
              <h2 className="min-w-0 flex-1 break-words font-semibold text-[#121c2a]">{order.shop.name}</h2>
              <span className="rounded-full bg-[#ffdad3]/70 px-2.5 py-1 text-xs font-semibold text-[#8e1200]">Cửa hàng</span>
            </div>

            <h2 id="ordered-products" className="mb-3 text-lg font-semibold text-[#121c2a]">Sản phẩm đã đặt</h2>
            <ul className="space-y-3">
              {order.items.map((item) => (
                <li key={item.id} className="flex min-w-0 items-center gap-3 rounded-xl bg-[#f5f7ff] p-3 sm:gap-4">
                  <div aria-hidden="true" className="grid size-20 shrink-0 place-items-center rounded-xl bg-[#e6eeff] text-[#b32007]">
                    <StoreIcon name="cart" className="size-8" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="break-words font-semibold leading-6 text-[#121c2a]">{item.product_name}</p>
                    <p className="mt-1 text-sm text-[#5b403b]">Số lượng x{item.quantity}</p>
                    <p className="mt-1 text-sm text-[#5b403b]">Đơn giá: {orderMoney.format(item.unit_price)}</p>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-2">
                    <strong className="text-right text-lg font-bold tabular-nums text-[#b32007]">
                      {orderMoney.format(item.line_total)}
                    </strong>
                    {order.status === 'completed' && (item.has_review
                      ? <span className="text-xs font-semibold text-[#006947]">Đã đánh giá</span>
                      : <ReviewButton itemId={item.id} productName={item.product_name} onDone={() => setOrder((current) => ({
                          ...current, items: current.items.map((line) => line.id === item.id ? { ...line, has_review: true } : line),
                        }))} />)}
                  </div>
                </li>
              ))}
            </ul>
            <div className="mt-4 flex flex-wrap justify-between gap-2 border-t border-[#e6eeff] pt-4 text-sm">
              <span className="text-[#5b403b]">Tổng tiền hàng</span>
              <strong className="tabular-nums text-[#121c2a]">{orderMoney.format(order.total_amount)}</strong>
            </div>
          </section>

          <OrderHistory order={order} />
        </div>

        <aside className="min-w-0 space-y-5">
          <ShippingCard order={order} />
          <PaymentCard order={order} />
        </aside>
      </div>
    </div>
  )
}

/** Đánh giá một dòng hàng của đơn đã hoàn tất (mỗi dòng một lần). */
function ReviewButton({ itemId, productName, onDone }: { itemId: string; productName: string; onDone: () => void }) {
  const [open, setOpen] = useState(false)
  const [rating, setRating] = useState(5)
  const [content, setContent] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string>()

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    setSaving(true)
    setError(undefined)
    try {
      await api.createReview(itemId, { rating, content: content.trim() || null })
      onDone()
    } catch (e) {
      if (e instanceof ApiError && e.slug === 'already-reviewed') onDone()
      else setError(buyerErrorMessage(e, 'Không gửi được đánh giá.'))
    } finally {
      setSaving(false)
    }
  }

  if (!open) {
    return <button type="button" className={secondaryAction} onClick={() => setOpen(true)}>Viết đánh giá</button>
  }
  return (
    <form onSubmit={submit} aria-label={`Đánh giá ${productName}`} className="w-64 space-y-2 rounded-xl bg-white p-3 text-left shadow-sm">
      <fieldset>
        <legend className="mb-1 text-xs font-semibold text-[#121c2a]">Chấm điểm</legend>
        <div className="flex gap-1">
          {[1, 2, 3, 4, 5].map((value) => (
            <button key={value} type="button" aria-label={`${value} sao`} aria-pressed={rating === value} onClick={() => setRating(value)}
              className={`size-8 rounded-lg text-sm font-bold ${value <= rating ? 'bg-[#ffdad3] text-[#b32007]' : 'bg-[#eff4ff] text-[#5b403b]'}`}>
              {value}
            </button>
          ))}
        </div>
      </fieldset>
      <label className="block text-xs font-semibold text-[#121c2a]" htmlFor={`review-${itemId}`}>Nhận xét (không bắt buộc)</label>
      <textarea id={`review-${itemId}`} maxLength={2000} rows={3} value={content} onChange={(e) => setContent(e.target.value)}
        className="w-full rounded-lg border border-[#d9e3f6] bg-[#f8f9ff] p-2 text-sm" />
      {error && <p role="alert" className="text-xs text-[#ba1a1a]">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" disabled={saving} className={dangerAction}>{saving ? 'Đang gửi…' : 'Gửi đánh giá'}</button>
        <button type="button" className={secondaryAction} onClick={() => setOpen(false)}>Hủy</button>
      </div>
    </form>
  )
}

function OrderProgress({ order }: { order: Order }) {
  const progressByStatus: Record<Order['status'], number> = {
    pending_payment: 0,
    paid: 1,
    shipping: 2,
    completed: 3,
    cancelled: order.paid_at ? 1 : 0,
  }
  const progress = progressByStatus[order.status]
  const steps = [
    { label: 'Chờ thanh toán', detail: order.paid_at ? orderDate.format(new Date(order.paid_at)) : 'Đang chờ thanh toán', icon: <StoreIcon name="wallet" className="size-5" /> },
    { label: 'Chờ giao', detail: order.paid_at ? 'Đang chuẩn bị' : 'Chờ xác nhận', icon: <StoreIcon name="store" className="size-5" /> },
    { label: 'Đang giao', detail: order.shipped_at ? orderDate.format(new Date(order.shipped_at)) : 'Chờ vận chuyển', icon: <StoreIcon name="truck" className="size-5" /> },
    { label: 'Đã giao', detail: order.completed_at ? orderDate.format(new Date(order.completed_at)) : 'Hoàn tất', icon: <StoreIcon name="check" className="size-5" /> },
  ]

  return (
    <section className={panel + ' overflow-x-auto'} aria-label="Tiến trình đơn hàng">
      <ol className="grid min-w-[620px] grid-cols-4">
        {steps.map((step, index) => {
          const complete = order.status === 'completed' || index < progress
          const active = index === progress && order.status !== 'cancelled'
          return (
            <li key={step.label} className="relative flex flex-col items-center px-2 text-center">
              {index < steps.length - 1 && (
                <span aria-hidden="true" className={'absolute top-5 left-1/2 right-[-50%] h-1 ' + (index < progress ? 'bg-[#b32007]' : 'bg-[#d9e3f6]')} />
              )}
              <span className={'relative z-10 grid size-10 place-items-center rounded-full shadow-sm ' + (
                complete ? 'bg-[#006947] text-white' :
                active ? 'bg-[#b32007] text-white ring-4 ring-[#ffdad3]/60' :
                'bg-[#eff4ff] text-[#5b403b]'
              )}>
                {step.icon}
              </span>
              <span className={'mt-2 text-sm font-semibold ' + (active ? 'text-[#b32007]' : 'text-[#121c2a]')}>{step.label}</span>
              <span className="mt-0.5 max-w-40 text-xs leading-5 text-[#5b403b]">{step.detail}</span>
            </li>
          )
        })}
      </ol>
      {order.status === 'cancelled' && (
        <p className="mt-4 rounded-xl bg-[#ffdad6]/60 px-4 py-3 text-sm font-medium text-[#93000a]">
          Đơn hàng đã hủy{order.cancelled_at ? ' · ' + orderDate.format(new Date(order.cancelled_at)) : ''}.
        </p>
      )}
    </section>
  )
}

function ShippingCard({ order }: { order: Order }) {
  return (
    <section className={panel} aria-labelledby="shipping-address-title">
      <div className="mb-4 flex items-center gap-3">
        <StoreIcon name="pin" className="size-5 text-[#b32007]" />
        <h2 id="shipping-address-title" className="text-lg font-semibold text-[#121c2a]">Địa chỉ nhận hàng</h2>
      </div>
      <div className="space-y-2 text-sm leading-6">
        <p className="font-semibold text-[#121c2a]">{order.shipping.name}</p>
        <p className="text-[#5b403b]">{order.shipping.phone}</p>
        <p className="break-words text-[#5b403b]">{order.shipping.address}</p>
      </div>
      <div className="mt-4 flex items-start gap-3 rounded-xl bg-[#eff4ff] p-3 text-sm leading-5 text-[#5b403b]">
        <StoreIcon name="shield" className="mt-0.5 size-4 shrink-0 text-[#006947]" />
        <p>Thông tin giao hàng được lưu trong đơn để shop xử lý.</p>
      </div>
    </section>
  )
}

function PaymentCard({ order }: { order: Order }) {
  return (
    <section className={panel} aria-labelledby="payment-information-title">
      <div className="mb-4 flex items-center gap-3">
        <StoreIcon name="wallet" className="size-5 text-[#b32007]" />
        <h2 id="payment-information-title" className="text-lg font-semibold text-[#121c2a]">Thông tin thanh toán</h2>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-[#eff4ff] px-4 py-3 text-sm">
        <span className="text-[#5b403b]">Phương thức</span>
        <span className="font-semibold text-[#121c2a]">Thanh toán mô phỏng E-Market</span>
      </div>
      <div className="mt-4 space-y-3 text-sm">
        <div className="flex justify-between gap-3">
          <span className="text-[#5b403b]">Tạm tính</span>
          <span className="font-medium tabular-nums text-[#121c2a]">{orderMoney.format(order.total_amount)}</span>
        </div>
        <div className="flex justify-between gap-3">
          <span className="text-[#5b403b]">Phí vận chuyển</span>
          <span className="text-xs text-[#5b403b]">Chưa tính</span>
        </div>
        <div className="flex justify-between gap-3 border-t border-[#e6eeff] pt-3">
          <span className="font-semibold text-[#121c2a]">Tổng thanh toán</span>
          <span className="text-lg font-bold tabular-nums text-[#b32007]">{orderMoney.format(order.total_amount)}</span>
        </div>
      </div>
      <p className="mt-3 text-xs leading-5 text-[#5b403b]">Giao dịch mô phỏng, không trừ tiền thật. Phí vận chuyển chưa được tính trong phiên bản hiện tại.</p>
      <Link to={'/checkout/' + order.checkout_id} className="mt-4 inline-flex min-h-10 items-center gap-2 rounded-lg px-3 text-sm font-semibold text-[#b32007] transition hover:bg-[#fff2ef]">
        Xem chứng từ thanh toán
        <StoreIcon name="arrow" className="size-4" />
      </Link>
    </section>
  )
}

function OrderHistory({ order }: { order: Order }) {
  const events = [
    { label: 'Đơn hàng đã được đặt', at: order.created_at, color: 'bg-[#006947]' },
    ...(order.paid_at ? [{ label: 'Thanh toán mô phỏng thành công', at: order.paid_at, color: 'bg-[#006947]' }] : []),
    ...(order.shipped_at ? [{ label: 'Đơn hàng đã được bàn giao vận chuyển', at: order.shipped_at, color: 'bg-[#b32007]' }] : []),
    ...(order.completed_at ? [{ label: 'Đơn hàng đã giao thành công', at: order.completed_at, color: 'bg-[#006947]' }] : []),
    ...(order.cancelled_at ? [{
      label: order.cancelled_by === 'seller' ? 'Gian hàng đã hủy đơn' : 'Người mua đã hủy đơn',
      at: order.cancelled_at,
      color: 'bg-[#ba1a1a]',
    }] : []),
  ]

  return (
    <section className={panel} aria-labelledby="order-history-title">
      <h2 id="order-history-title" className="text-lg font-semibold text-[#121c2a]">Lịch sử đơn hàng</h2>
      <ol className="mt-4 space-y-4">
        {events.map((event) => (
          <li key={event.label} className="flex gap-3">
            <span aria-hidden="true" className={'mt-1.5 size-2.5 shrink-0 rounded-full ' + event.color} />
            <div className="min-w-0">
              <p className="font-semibold text-[#121c2a]">{event.label}</p>
              <time className="mt-0.5 block text-sm text-[#5b403b]" dateTime={event.at}>
                {orderDate.format(new Date(event.at))}
              </time>
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}

function BuyerOrderBadge({ status }: { status: Order['status'] }) {
  const styles: Record<Order['status'], { label: string; color: string }> = {
    pending_payment: { label: 'Chờ thanh toán', color: 'bg-[#ffdad3] text-[#8e1200]' },
    paid: { label: 'Chờ giao', color: 'bg-[#ffdad3] text-[#8e1200]' },
    shipping: { label: 'Đang giao', color: 'bg-[#dfe9fc] text-[#273d62]' },
    completed: { label: 'Đã giao', color: 'bg-[#6ffbbe]/70 text-[#005236]' },
    cancelled: { label: 'Đã hủy', color: 'bg-[#ffdad6] text-[#93000a]' },
  }
  const { label, color } = styles[status]
  return (
    <span className={'inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ' + color}>
      <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />
      {label}
    </span>
  )
}
