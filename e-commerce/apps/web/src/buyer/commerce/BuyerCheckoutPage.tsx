import { useCallback, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { ApiError, api, type Cart, type CheckoutRequest, type CheckoutResult, type FieldError } from '../../shared/api/client'
import { useAuth } from '../../shared/auth/AuthContext'
import { Alert } from '../../shared/auth/components/ui'
import { BuyerStoreLayout } from '../../shared/layout/BuyerStoreLayout'
import { StoreIcon } from '../../shared/layout/StoreIcon'
import { ProductPhoto, productPrice } from '../catalog/catalogUi'
import { BuyerEmptyState, BuyerLoading, BuyerRequestError } from '../BuyerFeedback'
import { buyerErrorMessage, useBuyerRequest } from '../useBuyerRequest'

const panel = 'min-w-0 rounded-2xl bg-white p-5 shadow-sm sm:p-7'
const fieldControl = 'h-11 w-full rounded-lg border border-[#d9e3f6] bg-[#eff4ff] px-4 text-sm text-[#121c2a] placeholder:text-[#5b403b]/70 transition focus:border-[#b32007] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#b32007]/15 disabled:cursor-not-allowed disabled:opacity-60'
type Attempt = { key: string; body: CheckoutRequest }
type Review = { cart: Cart } | { result: CheckoutResult }

// Chỉ lưu mã xác nhận để có thể tìm kết quả sau khi tải lại.
function readKey(storageKey: string): string | null {
  try { return sessionStorage.getItem(storageKey) } catch { return null }
}

function saveKey(storageKey: string, key: string | null) {
  try {
    if (key === null) sessionStorage.removeItem(storageKey)
    else sessionStorage.setItem(storageKey, key)
  } catch { /* Vẫn có thể thử lại trong trang khi trình duyệt chặn lưu trữ. */ }
}

function newKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  return Array.from(bytes, (value) => value.toString(16).padStart(2, '0')).join('')
}

export default function BuyerCheckoutPage() {
  const { user } = useAuth()
  return user ? <CheckoutPage key={user.id} storageKey={'checkout:' + user.id} name={user.full_name} /> : null
}

function CheckoutPage({ storageKey, name }: { storageKey: string; name: string }) {
  const load = useCallback(async (): Promise<Review> => {
    const key = readKey(storageKey)
    if (key) {
      try {
        const result = await api.recoverCheckout(key)
        saveKey(storageKey, null)
        return { result }
      } catch (error) {
        if (!(error instanceof ApiError && error.status === 404)) throw error
      }
    }
    return { cart: await api.cart() }
  }, [storageKey])
  const { state, retry } = useBuyerRequest(load)

  if (state.status === 'ready' && 'result' in state.data) {
    return <Navigate to={'/checkout/' + state.data.result.id} replace />
  }

  return (
    <BuyerStoreLayout storefront>
      <div className="min-h-full bg-[#f8f9ff]">
        <div className="mx-auto max-w-7xl space-y-7 px-4 py-7 sm:px-6 sm:py-10 lg:px-8">
          <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <div className="mb-2 flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.12em] text-[#b32007]">
                <span>Bước 02 / 02</span>
                <span aria-hidden="true" className="text-[#8f706a]">•</span>
                <span className="normal-case tracking-normal text-[#5b403b]">Xác nhận &amp; hoàn tất đơn hàng</span>
              </div>
              <h1 className="text-3xl font-bold tracking-tight text-[#121c2a] sm:text-[2rem]">Thanh toán</h1>
            </div>
            <div className="flex min-h-11 w-fit items-center gap-2 rounded-full bg-white px-4 text-sm font-semibold text-[#121c2a] shadow-sm">
              <StoreIcon name="shield" className="size-5 text-[#006947]" />
              <span>Giao dịch được bảo mật bởi E-Market</span>
            </div>
          </header>

          {state.status === 'loading' && <BuyerLoading label="Đang tải thông tin thanh toán…" />}
          {state.status === 'error' && (
            <BuyerRequestError message={buyerErrorMessage(state.error, 'Không tải được thông tin thanh toán.')} retry={retry} />
          )}
          {state.status === 'ready' && 'cart' in state.data && (
            <ConfirmPurchase initial={state.data.cart} name={name} storageKey={storageKey} checkResult={retry} />
          )}
        </div>
      </div>
    </BuyerStoreLayout>
  )
}

function ConfirmPurchase({ initial, name, storageKey, checkResult }: {
  initial: Cart
  name: string
  storageKey: string
  checkResult: () => void
}) {
  const navigate = useNavigate()
  const submitting = useRef(false)
  const [cart, setCart] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [attempt, setAttempt] = useState<Attempt | null>(null)
  const [notice, setNotice] = useState('')
  const [fieldErrors, setFieldErrors] = useState<FieldError[]>([])
  const [previousPrices, setPreviousPrices] = useState<Record<string, number>>({})
  const [needsRefresh, setNeedsRefresh] = useState(false)
  const lines = cart.groups.flatMap(({ items }) => items)
  const itemCount = lines.reduce((sum, item) => sum + item.quantity, 0)
  const blocked = lines.some((item) => !item.is_active || item.quantity > item.available_quantity)
  const tooExpensive = BigInt(cart.subtotal_vnd) > BigInt(Number.MAX_SAFE_INTEGER)

  async function refreshReview() {
    setNeedsRefresh(true)
    try {
      setCart(await api.cart())
      setNeedsRefresh(false)
    } catch {
      setNotice('Chưa tải được giỏ hàng mới. Hãy cập nhật lại trước khi xác nhận.')
    }
  }

  function openResult(result: CheckoutResult) {
    saveKey(storageKey, null)
    navigate('/checkout/' + result.id, { replace: true })
  }

  async function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current || (!attempt && (blocked || tooExpensive || needsRefresh || !lines.length))) return
    const data = new FormData(event.currentTarget)
    const value = (key: string) => String(data.get(key) ?? '').trim()
    const street = value('street')
    const district = value('district')
    const city = value('city')
    const fullAddress = [street, district, city].filter(Boolean).join(', ')
    const current = attempt ?? {
      key: readKey(storageKey) ?? newKey(),
      body: {
        items: lines.map((item) => ({
          product_id: item.product_id, quantity: item.quantity, expected_unit_price: Number(item.unit_price_vnd),
        })),
        shipping: { name: value('name'), phone: value('phone'), address: fullAddress },
      },
    }

    submitting.current = true
    setBusy(true)
    setNotice('')
    setFieldErrors([])
    saveKey(storageKey, current.key)
    try {
      openResult(await api.confirmCheckout(current.key, current.body))
    } catch (error) {
      if (error instanceof ApiError && error.slug === 'idempotency-key-conflict') {
        try {
          openResult(await api.recoverCheckout(current.key))
        } catch {
          setAttempt(current)
          setNotice('Chưa tải được kết quả của lần xác nhận trước. Vui lòng thử lại.')
        }
      } else if (!(error instanceof ApiError) || error.status === 0 || error.status >= 500) {
        setAttempt(current)
        setNotice('Chưa nhận được kết quả thanh toán. Bạn có thể thử lại cùng lần xác nhận này.')
      } else {
        saveKey(storageKey, null)
        setAttempt(null)
        setNotice(error.message)
        setFieldErrors(error.errors)
        if (error.slug === 'price-changed') {
          setPreviousPrices(Object.fromEntries(current.body.items.map((item) => [item.product_id, item.expected_unit_price])))
        }
        if (['price-changed', 'cart-changed', 'product-unavailable', 'insufficient-stock'].includes(error.slug)) {
          await refreshReview()
        }
      }
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  if (!lines.length && !attempt) {
    return (
      <div className="space-y-3">
        {notice && <Alert>{notice}</Alert>}
        <BuyerEmptyState title="Giỏ hàng của bạn đang trống">
          {readKey(storageKey) && <button type="button" onClick={checkResult} className="font-semibold text-[#b32007] underline-offset-4 hover:underline">Kiểm tra lại kết quả thanh toán</button>}
          <Link to="/products" className="font-semibold text-[#b32007] underline-offset-4 hover:underline">Khám phá sản phẩm</Link>
        </BuyerEmptyState>
      </div>
    )
  }

  const revised = lines.some((item) => item.product_id in previousPrices && Number(item.unit_price_vnd) !== previousPrices[item.product_id])
  const field = (key: string) => fieldErrors.find((error) => error.field === 'shipping.' + key)?.message
  const buttonLabel = attempt ? 'Thử xác nhận lại' : revised ? 'Xác nhận giá mới và đặt hàng' : 'Đặt hàng'

  return (
    <div className="space-y-4">
      {notice && <Alert tone={revised && !needsRefresh ? 'info' : 'error'}>{notice}</Alert>}
      {needsRefresh && !busy && (
        <button type="button" className="rounded-lg px-3 py-2 text-sm font-semibold text-[#b32007] hover:bg-[#ffdad3]/50" onClick={async () => {
          setBusy(true)
          await refreshReview()
          setBusy(false)
        }}>Cập nhật giỏ hàng</button>
      )}

      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1.5fr)_minmax(21rem,1fr)] lg:gap-8">
        <div className="min-w-0 space-y-6">
          <form id="checkout-confirm" onSubmit={confirm} className={panel}>
            <SectionHeading
              icon={<StoreIcon name="pin" className="size-[22px]" />}
              title="Thông tin người nhận & địa chỉ giao hàng"
              description="Vui lòng nhập chính xác để đơn vị vận chuyển liên hệ"
              badge="Bắt buộc"
            />

            <div className="mt-7 grid grid-cols-1 gap-x-4 gap-y-5 sm:grid-cols-2">
              <CheckoutField
                name="name"
                label="Họ và tên"
                autoComplete="shipping name"
                maxLength={100}
                required
                defaultValue={name}
                error={field('name')}
                disabled={busy || !!attempt}
              />
              <CheckoutField
                name="phone"
                label="Số điện thoại"
                type="tel"
                autoComplete="shipping tel"
                maxLength={20}
                required
                error={field('phone')}
                disabled={busy || !!attempt}
              />
              <CheckoutField
                name="city"
                label="Tỉnh / Thành phố"
                autoComplete="shipping address-level1"
                maxLength={100}
                required
                disabled={busy || !!attempt}
                placeholder="Ví dụ: Hà Nội"
              />
              <CheckoutField
                name="district"
                label="Quận / Huyện"
                autoComplete="shipping address-level2"
                maxLength={100}
                required
                disabled={busy || !!attempt}
                placeholder="Ví dụ: Quận Ba Đình"
              />
              <CheckoutField
                name="street"
                label="Địa chỉ cụ thể"
                autoComplete="shipping street-address"
                maxLength={280}
                required
                error={field('address')}
                disabled={busy || !!attempt}
                placeholder="Số nhà, tên đường, phường/xã..."
                className="sm:col-span-2"
              />
              <p className="sm:col-span-2 -mt-2 text-xs leading-5 text-[#5b403b]">
                Địa chỉ đầy đủ sẽ được lưu cùng đơn hàng để người bán và đơn vị giao hàng có thể liên hệ.
              </p>
            </div>
          </form>

          <section aria-labelledby="payment-method-heading" className={panel}>
            <SectionHeading
              titleId="payment-method-heading"
              icon={<StoreIcon name="wallet" className="size-[22px]" />}
              title="Phương thức thanh toán"
              description="Lựa chọn hình thức thanh toán phù hợp với bạn"
            />
            <div className="mt-6 flex flex-col gap-3">
              <PaymentOption
                title="Thanh toán khi nhận hàng (COD)"
                description="Phương thức này chưa khả dụng trong phiên bản hiện tại."
                icon={<StoreIcon name="truck" className="size-[22px]" />}
                disabled
              />
              <PaymentOption
                title="Thanh toán mô phỏng E-Market"
                description="Xác nhận đơn hàng ngay. Đây là giao dịch mô phỏng, bạn không bị trừ tiền thật."
                icon={<StoreIcon name="wallet" className="size-[22px]" />}
                badge="Nhanh chóng"
                selected
              />
            </div>
          </section>
        </div>

        <aside aria-labelledby="checkout-summary" className="min-w-0 lg:sticky lg:top-24">
          <section className="rounded-2xl bg-white p-5 shadow-md sm:p-7">
            <div className="mb-6 flex items-center justify-between gap-3">
              <h2 id="checkout-summary" className="text-xl font-semibold text-[#121c2a]">Tóm tắt đơn hàng</h2>
              <span className="shrink-0 rounded-full bg-[#eff4ff] px-3 py-1 text-xs font-semibold text-[#5b403b]">
                {itemCount} sản phẩm
              </span>
            </div>

            <div className="space-y-4">
              {cart.groups.map(({ shop, items, subtotal_vnd }) => (
                <div key={shop.id} className="rounded-2xl bg-[#eff4ff] p-4">
                  <div className="mb-3 flex items-center justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-2">
                      <StoreIcon name="store" className="size-[18px] text-[#b32007]" />
                      <h3 className="min-w-0 break-words text-sm font-semibold text-[#121c2a]">{shop.name}</h3>
                    </div>
                    <span className="shrink-0 text-xs font-medium text-[#5b403b]">{shop.province.name}</span>
                  </div>

                  <ul className="space-y-2">
                    {items.map((item) => {
                      const old = previousPrices[item.product_id]
                      const changed = old !== undefined && old !== Number(item.unit_price_vnd)
                      return (
                        <li key={item.product_id} className="flex min-w-0 items-center gap-3 rounded-xl bg-white p-2">
                          <div className="size-[68px] shrink-0 overflow-hidden rounded-lg bg-[#e6eeff] p-1">
                            <ProductPhoto url={item.image_url} alt="" lazy />
                          </div>
                          <div className="min-w-0 flex-1">
                            <p className="line-clamp-2 break-words text-sm font-semibold leading-5 text-[#121c2a]">{item.name}</p>
                            <p className="mt-1 text-xs leading-5 text-[#5b403b]">Số lượng: {item.quantity}</p>
                            <p className="mt-1 break-words text-sm font-bold tabular-nums text-[#b32007]">
                              {productPrice.format(BigInt(item.unit_price_vnd))}
                            </p>
                            {item.price_changed && (
                              <p className="mt-1 text-xs text-[#8a4b13]">Giá đã thay đổi từ khi thêm vào giỏ.</p>
                            )}
                            {changed && (
                              <p className="mt-1 text-xs text-[#8a4b13]">
                                Giá mới: {productPrice.format(BigInt(item.unit_price_vnd))} (trước đó {productPrice.format(old)})
                              </p>
                            )}
                          </div>
                          <span className="shrink-0 self-start text-xs font-semibold tabular-nums text-[#121c2a]">
                            {productPrice.format(BigInt(item.line_total_vnd))}
                          </span>
                        </li>
                      )
                    })}
                  </ul>

                  <div className="mt-3 flex items-center justify-between gap-3 border-t border-[#d9e3f6] pt-3 text-xs">
                    <span className="text-[#5b403b]">Tạm tính cửa hàng</span>
                    <span className="font-semibold tabular-nums text-[#121c2a]">{productPrice.format(BigInt(subtotal_vnd))}</span>
                  </div>
                </div>
              ))}
            </div>

            <div className="mt-5 space-y-3 rounded-2xl bg-[#f5f7ff] p-4">
              <div className="flex items-center justify-between gap-3 text-sm">
                <span className="text-[#5b403b]">Tổng tiền hàng</span>
                <span className="font-semibold tabular-nums text-[#121c2a]">{productPrice.format(BigInt(cart.subtotal_vnd))}</span>
              </div>
              <div className="flex items-center justify-between gap-3 text-sm">
                <span className="text-[#5b403b]">Phí vận chuyển</span>
                <span className="text-xs font-medium text-[#5b403b]">Chưa tính</span>
              </div>
              <div className="flex items-center justify-between gap-3 border-t border-[#d9e3f6] pt-3">
                <span className="font-semibold text-[#121c2a]">Tổng thanh toán</span>
                <span className="min-w-0 break-words text-right text-xl font-bold tabular-nums text-[#b32007]">
                  {productPrice.format(BigInt(cart.subtotal_vnd))}
                </span>
              </div>
              <p className="text-xs leading-5 text-[#5b403b]">
                Phí giao hàng chưa được tính trong tổng tiền của phiên bản hiện tại.
              </p>
            </div>

            {blocked && (
              <p className="mt-4 rounded-xl bg-[#fff5e8] p-3 text-sm leading-5 text-[#754617]">
                Hãy quay lại giỏ hàng để cập nhật các món thiếu hàng hoặc ngừng bán.
              </p>
            )}
            {tooExpensive && (
              <p className="mt-4 rounded-xl bg-[#fff5e8] p-3 text-sm leading-5 text-[#754617]">
                Tổng tiền vượt giới hạn. Hãy giảm số lượng trong giỏ hàng.
              </p>
            )}

            <button
              type="submit"
              form="checkout-confirm"
              disabled={busy || (!attempt && (blocked || tooExpensive || needsRefresh))}
              className="mt-5 flex min-h-12 w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-br from-[#d73b20] to-[#b32007] px-4 py-3 text-sm font-semibold text-white shadow-[0_16px_28px_-15px_rgba(183,35,10,0.55)] transition hover:brightness-95 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-55"
            >
              <span>{busy ? 'Đang xử lý…' : buttonLabel}</span>
              {!busy && <StoreIcon name="arrow" className="size-5" />}
            </button>
            <p className="mt-3 text-center text-xs leading-5 text-[#5b403b]">
              Đơn hàng được xác nhận bằng giao dịch mô phỏng E-Market.
            </p>
          </section>
        </aside>
      </div>
    </div>
  )
}

function SectionHeading({ icon, title, description, badge, titleId }: {
  icon: ReactNode
  title: string
  description: string
  badge?: string
  titleId?: string
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="flex min-w-0 items-center gap-3">
        <div className="grid size-11 shrink-0 place-items-center rounded-xl bg-[#ffdad3] text-[#b32007]">
          {icon}
        </div>
        <div className="min-w-0">
          <h2 id={titleId} className="text-lg font-semibold leading-6 text-[#121c2a] sm:text-xl">{title}</h2>
          <p className="mt-1 text-xs leading-5 text-[#5b403b] sm:text-sm">{description}</p>
        </div>
      </div>
      {badge && <span className="hidden shrink-0 rounded-full bg-[#ffdad3]/60 px-3 py-1 text-xs font-semibold text-[#b32007] sm:inline-block">{badge}</span>}
    </div>
  )
}

function CheckoutField({ name, label, autoComplete, type = 'text', maxLength, required = false, defaultValue, error, disabled, placeholder, className = '' }: {
  name: string
  label: string
  autoComplete?: string
  type?: string
  maxLength: number
  required?: boolean
  defaultValue?: string
  error?: string
  disabled: boolean
  placeholder?: string
  className?: string
}) {
  return (
    <div className={'min-w-0 ' + className}>
      <label htmlFor={'checkout-' + name} className="mb-2 block text-sm font-semibold text-[#121c2a]">
        {label}{required && <span className="text-[#b32007]"> *</span>}
      </label>
      <input
        id={'checkout-' + name}
        name={name}
        type={type}
        autoComplete={autoComplete}
        maxLength={maxLength}
        required={required}
        defaultValue={defaultValue}
        placeholder={placeholder}
        disabled={disabled}
        aria-invalid={!!error}
        aria-describedby={error ? 'checkout-' + name + '-error' : undefined}
        className={fieldControl + (error ? ' border-[#ba1a1a] ring-2 ring-[#ba1a1a]/15' : '')}
      />
      {error && <p id={'checkout-' + name + '-error'} className="mt-1 text-xs leading-5 text-[#ba1a1a]">{error}</p>}
    </div>
  )
}

function PaymentOption({ title, description, icon, selected = false, disabled = false, badge }: {
  title: string
  description: string
  icon: ReactNode
  selected?: boolean
  disabled?: boolean
  badge?: string
}) {
  return (
    <div
      aria-label={title + (disabled ? ', chưa khả dụng' : selected ? ', đang chọn' : '')}
      className={'flex items-start gap-3 rounded-2xl border p-4 transition-colors ' + (
        selected ? 'border-transparent bg-[#fff2ef] shadow-sm' :
        disabled ? 'border-transparent bg-[#f5f7fb] opacity-75' :
        'border-transparent bg-[#eff4ff]'
      )}
    >
      <span aria-hidden="true" className={'mt-0.5 grid size-5 shrink-0 place-items-center rounded-full ' + (selected ? 'bg-[#b32007]' : 'bg-[#d9e3f6]')}>
        {selected && <span className="size-2 rounded-full bg-white" />}
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span className="font-semibold text-[#121c2a]">{title}</span>
            {badge && <span className="rounded-full bg-[#6ffbbe]/70 px-2.5 py-0.5 text-xs font-semibold text-[#005236]">{badge}</span>}
            {disabled && <span className="rounded-full bg-[#e6eeff] px-2.5 py-0.5 text-xs font-medium text-[#5b403b]">Chưa hỗ trợ</span>}
          </div>
          <span aria-hidden="true" className={selected ? 'text-[#b32007]' : 'text-[#5b403b]'}>{icon}</span>
        </div>
        <p className="mt-1 text-sm leading-6 text-[#5b403b]">{description}</p>
      </div>
    </div>
  )
}
