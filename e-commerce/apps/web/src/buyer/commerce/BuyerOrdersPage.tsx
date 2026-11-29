import { useCallback, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, type Order, type OrderPage, type OrderStatus } from '../../shared/api/client'
import { Alert } from '../../shared/auth/components/ui'
import { StoreIcon } from '../../shared/layout/StoreIcon'
import { BuyerStoreLayout } from '../../shared/layout/BuyerStoreLayout'
import { orderDate, orderMoney, orderStatusOptions } from '../../shared/orders/orderUi'
import { BuyerEmptyState, BuyerLoading, BuyerRequestError, buyerLink } from '../BuyerFeedback'
import { buyerErrorMessage, useBuyerRequest } from '../useBuyerRequest'

const allStatusOptions: { value: OrderStatus | undefined; label: string }[] = [
  { value: undefined, label: 'Tất cả' },
  ...orderStatusOptions.map(([value, { label }]) => ({ value, label })),
]

export default function BuyerOrdersPage() {
  const [params, setParams] = useSearchParams()
  const status = orderStatusOptions.find(([value]) => value === params.get('status'))?.[0]
  const load = useCallback(() => api.buyerOrders({ status }), [status])
  const { state, retry } = useBuyerRequest(load)

  function selectStatus(value: OrderStatus | undefined) {
    setParams(value ? { status: value } : {})
  }

  return (
    <BuyerStoreLayout storefront>
      <div className="min-h-full bg-[#f8f9ff]">
        <div className="mx-auto max-w-7xl space-y-5 px-4 py-7 sm:px-6 sm:py-10 lg:px-8">
          <header className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
            <div>
              <p className="mb-2 text-xs font-semibold uppercase tracking-[0.12em] text-[#b32007]">Quản lý đơn hàng</p>
              <h1 className="text-3xl font-bold tracking-tight text-[#121c2a] sm:text-[2rem]">Đơn mua</h1>
            </div>
            {state.status === 'ready' && <OrdersOverview count={state.data.items.length} hasMore={!!state.data.next_cursor} />}
          </header>

          <nav aria-label="Trạng thái đơn hàng" className="-mx-1 overflow-x-auto rounded-2xl bg-white px-4 shadow-sm">
            <div role="tablist" className="flex min-w-max items-center gap-8">
              {allStatusOptions.map(({ value, label }) => {
                const selected = status === value
                return (
                  <button
                    key={value ?? 'all'}
                    id={'orders-tab-' + (value ?? 'all')}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    aria-controls="buyer-order-list"
                    onClick={() => selectStatus(value)}
                    className={'relative min-h-14 shrink-0 px-1 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-[-4px] focus-visible:outline-[#b32007] ' + (
                      selected ? 'text-[#b32007]' : 'text-[#5b403b] hover:text-[#121c2a]'
                    )}
                  >
                    {label}
                    {selected && <span aria-hidden="true" className="absolute inset-x-0 bottom-0 h-0.5 rounded-full bg-[#b32007]" />}
                  </button>
                )
              })}
            </div>
          </nav>

          <div id="buyer-order-list" role="tabpanel" aria-labelledby={'orders-tab-' + (status ?? 'all')} className="min-w-0">
            {state.status === 'loading' && <BuyerLoading label="Đang tải đơn mua…" />}
            {state.status === 'error' && (
              <BuyerRequestError message={buyerErrorMessage(state.error, 'Không tải được đơn mua.')} retry={retry} />
            )}
            {state.status === 'ready' && !state.data.items.length && (
              <BuyerEmptyState title={status ? 'Không có đơn ở trạng thái này' : 'Bạn chưa có đơn mua'}>
                <Link to={status ? '/orders' : '/products'} className={buyerLink}>
                  {status ? 'Xem tất cả đơn' : 'Khám phá sản phẩm'}
                </Link>
              </BuyerEmptyState>
            )}
            {state.status === 'ready' && !!state.data.items.length && (
              <OrderList key={status ?? 'all'} initial={state.data} status={status} />
            )}
          </div>
        </div>
      </div>
    </BuyerStoreLayout>
  )
}

function OrdersOverview({ count, hasMore }: { count: number; hasMore: boolean }) {
  return (
    <div className="flex min-h-[76px] items-center gap-4 rounded-2xl bg-white px-5 py-3 shadow-sm">
      <div>
        <p className="text-xs text-[#5b403b]">Đơn đang hiển thị</p>
        <p className="mt-0.5 text-lg font-bold text-[#121c2a]">{count} đơn hàng</p>
      </div>
      <span aria-hidden="true" className="h-10 w-px bg-[#d9e3f6]" />
      <div className="flex items-center gap-2 text-[#b32007]">
        <StoreIcon name="store" className="size-5" />
        <p className="max-w-36 text-xs leading-5 text-[#5b403b]">
          {hasMore ? 'Các đơn mới nhất trong danh sách' : 'Đã tải hết danh sách này'}
        </p>
      </div>
    </div>
  )
}

function OrderList({ initial, status }: { initial: OrderPage; status?: OrderStatus }) {
  const [page, setPage] = useState(initial)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  async function loadMore() {
    if (!page.next_cursor || loading) return
    setLoading(true)
    setError('')
    try {
      const next = await api.buyerOrders({ status, cursor: page.next_cursor })
      setPage((previous) => {
        const ids = new Set(previous.items.map(({ id }) => id))
        return { items: [...previous.items, ...next.items.filter(({ id }) => !ids.has(id))], next_cursor: next.next_cursor }
      })
    } catch (failure) {
      setError(buyerErrorMessage(failure, 'Không tải được các đơn tiếp theo.'))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-4">
      <ul aria-label="Đơn mua theo shop" className="space-y-4">
        {page.items.map((order) => (
          <li key={order.id}>
            <OrderCard order={order} status={status} />
          </li>
        ))}
      </ul>
      {error && <Alert tone="error">{error}</Alert>}
      {page.next_cursor && (
        <button
          type="button"
          className="mx-auto flex min-h-11 items-center justify-center rounded-xl border border-[#d9e3f6] bg-white px-5 py-2 text-sm font-semibold text-[#121c2a] transition hover:border-[#b32007] hover:text-[#b32007] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#b32007] disabled:cursor-not-allowed disabled:opacity-50"
          disabled={loading}
          onClick={loadMore}
        >
          {loading ? 'Đang tải…' : 'Tải thêm đơn mua'}
        </button>
      )}
    </div>
  )
}

function OrderCard({ order, status }: { order: Order; status?: OrderStatus }) {
  const firstItem = order.items[0]
  const otherCount = Math.max(0, order.items.length - 1)
  const date = new Date(order.created_at)
  const orderNumber = order.id.replaceAll('-', '').slice(0, 8).toUpperCase()
  const detailsPath = '/orders/' + order.id + (status ? '?status=' + status : '')

  return (
    <Link
      to={detailsPath}
      className="group block overflow-hidden rounded-2xl bg-white shadow-sm transition-shadow hover:shadow-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#b32007]"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 bg-[#eff4ff]/80 px-4 py-4 sm:px-6">
        <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
          <div className="flex min-w-0 items-center gap-2">
            <StoreIcon name="store" className="size-[18px] text-[#b32007]" />
            <h2 className="min-w-0 break-words font-semibold text-[#121c2a]">{order.shop.name}</h2>
          </div>
          <span aria-hidden="true" className="hidden text-[#e4beb7] sm:inline">•</span>
          <span className="font-mono text-xs font-semibold text-[#5b403b]">#{orderNumber}</span>
          <span aria-hidden="true" className="hidden text-[#e4beb7] sm:inline">•</span>
          <time className="text-xs text-[#5b403b]" dateTime={order.created_at}>{orderDate.format(date)}</time>
        </div>
        <BuyerOrderBadge status={order.status} />
      </div>

      <div className="flex flex-col justify-between gap-4 p-4 sm:flex-row sm:items-center sm:gap-6 sm:px-6 sm:py-5">
        <div className="flex min-w-0 items-center gap-4">
          <div aria-hidden="true" className="grid size-20 shrink-0 place-items-center rounded-xl bg-[#eff4ff] text-[#b32007]">
            <StoreIcon name="cart" className="size-8" />
          </div>
          <div className="min-w-0">
            <h3 className="line-clamp-2 break-words font-semibold leading-6 text-[#121c2a] group-hover:text-[#b32007]">
              {firstItem?.product_name ?? 'Đơn hàng'}
            </h3>
            <p className="mt-1 text-sm text-[#5b403b]">
              Số lượng: x{firstItem?.quantity ?? 0}
              {otherCount > 0 && ' · và ' + otherCount + ' sản phẩm khác'}
            </p>
          </div>
        </div>

        <div className="flex shrink-0 items-center justify-between gap-4 border-t border-[#e6eeff] pt-3 sm:flex-col sm:items-end sm:border-0 sm:pt-0">
          <div className="flex items-baseline gap-1.5">
            <span className="text-xs text-[#5b403b]">Thành tiền:</span>
            <span className="text-lg font-bold tabular-nums text-[#b32007]">{orderMoney.format(order.total_amount)}</span>
          </div>
          <span className="inline-flex items-center gap-1 text-sm font-semibold text-[#b32007] group-hover:text-[#d73b20]">
            Xem chi tiết <span aria-hidden="true">→</span>
          </span>
        </div>
      </div>
    </Link>
  )
}

function BuyerOrderBadge({ status }: { status: OrderStatus }) {
  const styles: Record<OrderStatus, { label: string; color: string }> = {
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