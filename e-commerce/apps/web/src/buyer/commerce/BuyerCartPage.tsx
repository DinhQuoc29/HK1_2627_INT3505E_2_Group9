import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, api, type Cart, type CartLine } from '../../shared/api/client'
import { Alert } from '../../shared/auth/components/ui'
import { BuyerStoreLayout } from '../../shared/layout/BuyerStoreLayout'
import { StoreIcon } from '../../shared/layout/StoreIcon'
import { ProductPhoto, productPrice } from '../catalog/catalogUi'
import { BuyerEmptyState, BuyerLoading, BuyerRequestError } from '../BuyerFeedback'
import { buyerErrorMessage, useBuyerRequest } from '../useBuyerRequest'

const money = (amount: string) => productPrice.format(BigInt(amount))
const surface = 'rounded-2xl bg-white shadow-sm'

export default function BuyerCartPage() {
  const { state, retry } = useBuyerRequest(api.cart)

  return (
    <BuyerStoreLayout storefront>
      <div className="min-h-full bg-[#f8f9ff]">
        <div className="mx-auto max-w-7xl px-4 py-7 sm:px-6 sm:py-10 lg:px-8">
          <header className="mb-7 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <p className="mb-2 text-xs font-semibold uppercase tracking-[0.12em] text-[#b32007]">Mua sắm</p>
              <h1 className="text-3xl font-bold tracking-tight text-[#121c2a] sm:text-[2rem]">Giỏ hàng</h1>
            </div>
            {state.status === 'ready' && <CartOverview cart={state.data} />}
          </header>

          {state.status === 'loading' && <BuyerLoading label="Đang tải giỏ hàng…" />}
          {state.status === 'error' && (
            <BuyerRequestError message={buyerErrorMessage(state.error, 'Không tải được giỏ hàng.')} retry={retry} />
          )}
          {state.status === 'ready' && <CartContents initial={state.data} />}
        </div>
      </div>
    </BuyerStoreLayout>
  )
}

function CartOverview({ cart }: { cart: Cart }) {
  const count = cart.groups.reduce((sum, group) => sum + group.items.reduce((subtotal, item) => subtotal + item.quantity, 0), 0)
  return (
    <div className="flex min-h-[76px] items-center gap-4 rounded-2xl bg-white px-5 py-3 shadow-sm">
      <div>
        <p className="text-xs text-[#5b403b]">Sản phẩm trong giỏ</p>
        <p className="mt-0.5 text-lg font-bold text-[#121c2a]">{count} món</p>
      </div>
      <span aria-hidden="true" className="h-10 w-px bg-[#e4beb7]" />
      <div>
        <p className="text-xs text-[#5b403b]">Tạm tính</p>
        <p className="mt-0.5 text-lg font-bold tabular-nums text-[#b32007]">{money(cart.subtotal_vnd)}</p>
      </div>
    </div>
  )
}

function CartContents({ initial }: { initial: Cart }) {
  const [cart, setCart] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<{ tone: 'success' | 'error'; text: string }>()
  const hasUnavailable = cart.groups.some(({ items }) => items.some((item) =>
    !item.is_active || item.available_quantity < item.quantity,
  ))
  const itemCount = cart.groups.reduce((sum, group) => sum + group.items.reduce((subtotal, item) => subtotal + item.quantity, 0), 0)

  async function change(action: () => Promise<Cart>, success: string) {
    if (busy) return
    setBusy(true)
    setMessage(undefined)
    try {
      setCart(await action())
      setMessage({ tone: 'success', text: success })
    } catch (error) {
      setMessage({ tone: 'error', text: buyerErrorMessage(error, 'Không cập nhật được giỏ hàng.') })
      if (error instanceof ApiError && (error.status === 404 || error.status === 409)) {
        // Giá hoặc tồn kho có thể đã đổi trong lúc người mua đang xem.
        const latest = await api.cart().catch(() => null)
        if (latest) setCart(latest)
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4" aria-busy={busy}>
      {message && <Alert tone={message.tone}>{message.text}</Alert>}
      {cart.groups.length === 0 ? (
        <BuyerEmptyState title="Giỏ hàng của bạn đang trống">
          <Link to="/products" className="font-semibold text-[#b32007] underline-offset-4 hover:underline">Khám phá sản phẩm</Link>
        </BuyerEmptyState>
      ) : (
        <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,1fr)_19rem] lg:gap-7">
          <div className="min-w-0 space-y-4">
            {cart.groups.map(({ shop, items, subtotal_vnd }) => {
              const shopCount = items.reduce((sum, item) => sum + item.quantity, 0)
              return (
                <section key={shop.id} aria-labelledby={'cart-shop-' + shop.id} className={surface + ' min-w-0 overflow-hidden'}>
                  <header className="flex flex-wrap items-center justify-between gap-3 bg-[#eff4ff] px-4 py-4 sm:px-6">
                    <div className="flex min-w-0 items-center gap-3">
                      <StoreIcon name="store" className="size-[20px] text-[#b32007]" />
                      <h2 id={'cart-shop-' + shop.id} className="min-w-0 break-words font-semibold text-[#121c2a]">{shop.name}</h2>
                      <span aria-hidden="true" className="hidden text-[#e4beb7] sm:inline">•</span>
                      <span className="hidden text-sm text-[#5b403b] sm:inline">{shop.province.name}</span>
                    </div>
                    <span className="shrink-0 rounded-full bg-white px-3 py-1 text-xs font-semibold text-[#5b403b]">{shopCount} món</span>
                  </header>

                  <ul className="divide-y divide-[#e6eeff] px-4 sm:px-6">
                    {items.map((item) => (
                      <CartItem
                        key={item.product_id + ':' + item.quantity}
                        item={item}
                        busy={busy}
                        save={(quantity) => change(() => api.changeCartItem(item.product_id, quantity), 'Đã cập nhật số lượng.')}
                        remove={() => change(() => api.removeCartItem(item.product_id), 'Đã xóa sản phẩm khỏi giỏ.')}
                      />
                    ))}
                  </ul>

                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#e6eeff] px-4 py-3 text-sm sm:px-6">
                    <span className="text-[#5b403b]">Tạm tính của cửa hàng</span>
                    <strong className="tabular-nums text-[#121c2a]">{money(subtotal_vnd)}</strong>
                  </div>
                </section>
              )
            })}
          </div>

          <aside aria-labelledby="cart-summary-title" className="min-w-0 lg:sticky lg:top-24">
            <section className={surface + ' space-y-4 p-5 sm:p-6'}>
              <div className="flex items-center justify-between gap-3">
                <h2 id="cart-summary-title" className="text-lg font-semibold text-[#121c2a]">Tóm tắt giỏ hàng</h2>
                <span className="shrink-0 rounded-full bg-[#eff4ff] px-3 py-1 text-xs font-semibold text-[#5b403b]">{itemCount} món</span>
              </div>
              <div className="flex items-center justify-between gap-3 border-b border-[#e6eeff] pb-4 text-sm">
                <span className="text-[#5b403b]">Tổng tiền hàng</span>
                <span className="font-semibold tabular-nums text-[#121c2a]">{money(cart.subtotal_vnd)}</span>
              </div>
              <div className="flex items-end justify-between gap-3">
                <span className="font-semibold text-[#121c2a]">Tạm tính</span>
                <span className="min-w-0 break-words text-right text-xl font-bold tabular-nums text-[#b32007]">{money(cart.subtotal_vnd)}</span>
              </div>
              <p className="text-xs leading-5 text-[#5b403b]">Phí vận chuyển sẽ được hiển thị ở bước thanh toán.</p>

              {hasUnavailable && (
                <div className="rounded-xl bg-[#fff5e8] p-3 text-sm leading-5 text-[#754617]">
                  Có sản phẩm đã ngừng bán hoặc không đủ tồn kho. Hãy cập nhật số lượng hoặc xóa sản phẩm trước khi thanh toán.
                </div>
              )}
              {hasUnavailable ? (
                <button type="button" disabled className="min-h-12 w-full cursor-not-allowed rounded-lg bg-[#d9e3f6] px-4 text-sm font-semibold text-[#5b403b]">
                  Cập nhật giỏ hàng để thanh toán
                </button>
              ) : (
                <Link to="/checkout" className="flex min-h-12 items-center justify-center gap-2 rounded-lg bg-gradient-to-br from-[#d73b20] to-[#b32007] px-4 text-sm font-semibold text-white shadow-[0_14px_24px_-14px_rgba(183,35,10,0.55)] transition hover:brightness-95 active:scale-[0.99]">
                  Tiến hành thanh toán
                  <StoreIcon name="arrow" className="size-5" />
                </Link>
              )}
              <Link to="/products" className="flex min-h-10 items-center justify-center rounded-lg px-3 text-sm font-semibold text-[#b32007] transition hover:bg-[#fff2ef]">
                Tiếp tục mua sắm
              </Link>
            </section>
          </aside>
        </div>
      )}
    </div>
  )
}

function CartItem({ item, busy, save, remove }: {
  item: CartLine
  busy: boolean
  save: (quantity: number) => Promise<void>
  remove: () => Promise<void>
}) {
  let stockNotice = ''
  if (!item.is_active) stockNotice = 'Sản phẩm đã ngừng bán'
  else if (item.available_quantity === 0) stockNotice = 'Sản phẩm đã hết hàng'
  else if (item.available_quantity < item.quantity) stockNotice = 'Chỉ còn ' + item.available_quantity + ' món trong kho'

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const quantity = Number(new FormData(event.currentTarget).get('quantity'))
    if (Number.isSafeInteger(quantity) && quantity > 0 && quantity !== item.quantity) void save(quantity)
  }

  return (
    <li className="grid min-w-0 grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 gap-y-3 py-4 sm:grid-cols-[5rem_minmax(0,1fr)_auto] sm:items-center sm:gap-x-4 sm:py-5">
      <div className="size-[4.5rem] overflow-hidden rounded-xl bg-[#eff4ff] p-1 sm:size-20">
        <ProductPhoto url={item.image_url} alt="" lazy />
      </div>

      <div className="min-w-0">
        <h3 className="break-words text-sm font-semibold leading-5 text-[#121c2a] sm:text-base">
          {item.is_active ? <Link to={'/products/' + item.product_id} className="hover:text-[#b32007] hover:underline">{item.name}</Link> : item.name}
        </h3>
        <p className="mt-1 text-xs leading-5 text-[#5b403b] sm:text-sm">{money(item.unit_price_vnd)} / món</p>
        <p className="mt-1 text-sm font-semibold tabular-nums text-[#b32007]">Thành tiền: {money(item.line_total_vnd)}</p>
        {item.price_changed && <p className="mt-1 text-xs leading-5 text-[#8a4b13]">Giá đã thay đổi từ khi thêm vào giỏ.</p>}
        {stockNotice && <p className="mt-1 text-xs leading-5 text-[#8a4b13]">{stockNotice}</p>}
      </div>

      <div className="col-span-2 flex min-w-0 flex-wrap items-end justify-between gap-3 sm:col-span-1 sm:flex-col sm:items-end sm:justify-center">
        {item.available_quantity > 0 ? (
          <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
            <div>
              <label htmlFor={'cart-quantity-' + item.product_id} className="mb-1 block text-[11px] font-semibold text-[#5b403b]">Số lượng</label>
              <input
                id={'cart-quantity-' + item.product_id}
                aria-label={'Số lượng của ' + item.name}
                name="quantity"
                type="number"
                min={1}
                max={item.available_quantity}
                step={1}
                defaultValue={item.quantity}
                required
                disabled={busy}
                className="h-10 w-20 rounded-lg border border-[#d9e3f6] bg-[#eff4ff] px-2 text-center text-sm font-semibold tabular-nums text-[#121c2a] focus:border-[#b32007] focus:outline-none focus:ring-2 focus:ring-[#b32007]/15 disabled:opacity-60"
              />
            </div>
            <button type="submit" disabled={busy} className="min-h-10 rounded-lg px-3 text-sm font-semibold text-[#b32007] transition hover:bg-[#fff2ef] disabled:opacity-50">
              Cập nhật
            </button>
          </form>
        ) : (
          <p className="text-xs text-[#5b403b]">Số lượng: {item.quantity}</p>
        )}
        <button
          type="button"
          aria-label={'Xóa ' + item.name + ' khỏi giỏ'}
          disabled={busy}
          onClick={() => void remove()}
          className="min-h-10 rounded-lg px-3 text-sm font-semibold text-[#b32007] transition hover:bg-[#fff2ef] disabled:opacity-50"
        >
          Xóa
        </button>
      </div>
    </li>
  )
}