import { useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { api, type Cart } from '../../shared/api/client'
import { useAuth } from '../../shared/auth/AuthContext'
import { Alert, Spinner } from '../../shared/auth/components/ui'
import { StoreIcon } from '../../shared/layout/StoreIcon'
import { buyerErrorMessage } from '../useBuyerRequest'

const quantityButton = 'grid size-9 shrink-0 cursor-pointer place-items-center rounded-md transition-colors hover:bg-(--store-soft) disabled:cursor-default disabled:opacity-40'
const purchaseButton = 'flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-lg px-2 py-2 text-sm font-semibold transition-colors disabled:cursor-wait disabled:opacity-60'

export function AddToCart({ productId, limit, onAdded }: { productId: string; limit: number; onAdded: (cart: Cart, quantity: number) => void }) {
  const { status, user } = useAuth()
  const { pathname, search } = useLocation()
  const navigate = useNavigate()
  const [quantity, setQuantity] = useState('1')
  const [action, setAction] = useState<'cart' | 'checkout'>()
  const [message, setMessage] = useState<{ tone: 'success' | 'error'; text: string }>()
  const selected = Math.trunc(Number(quantity)) || 1
  const busy = action !== undefined

  if (limit < 1 || status === 'loading' || (user && user.role !== 'buyer')) return null

  function changeQuantity(delta: number) {
    setQuantity(String(Math.min(limit, Math.max(1, selected + delta))))
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    if (!user) {
      navigate('/login', { state: { from: pathname + search } })
      return
    }
    const submitter = (event.nativeEvent as SubmitEvent).submitter
    const nextAction = submitter instanceof HTMLButtonElement && submitter.value === 'checkout' ? 'checkout' : 'cart'
    setAction(nextAction)
    setMessage(undefined)
    try {
      onAdded(await api.addCartItem(productId, Number(quantity)), Number(quantity))
      if (nextAction === 'checkout') navigate('/checkout')
      else setMessage({ tone: 'success', text: 'Đã thêm sản phẩm vào giỏ hàng.' })
    } catch (error) {
      setMessage({ tone: 'error', text: buyerErrorMessage(error, 'Không thể thêm sản phẩm vào giỏ.') })
    } finally {
      setAction(undefined)
    }
  }

  return (
    <div className="space-y-4">
      <form onSubmit={submit} className="space-y-6">
        <div className="space-y-2">
          <label htmlFor="product-quantity" className="block text-sm font-semibold">Số lượng</label>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <div className="inline-flex items-center rounded-lg bg-white p-1 shadow-xs">
              <button type="button" aria-label="Giảm số lượng" className={quantityButton} disabled={busy || selected <= 1} onClick={() => changeQuantity(-1)}>
                <StoreIcon name="minus" className="size-[18px]" />
              </button>
              <input
                id="product-quantity"
                name="quantity"
                type="number"
                inputMode="numeric"
                min={1}
                max={limit}
                step={1}
                value={quantity}
                onChange={(event) => setQuantity(event.target.value)}
                required
                disabled={busy}
                className="h-9 w-15 appearance-none rounded-sm bg-transparent text-center text-base font-semibold tabular-nums focus-visible:outline-2 focus-visible:outline-(--store-primary) [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                style={{ MozAppearance: 'textfield' }}
              />
              <button type="button" aria-label="Tăng số lượng" className={quantityButton} disabled={busy || selected >= limit} onClick={() => changeQuantity(1)}>
                <StoreIcon name="plus" className="size-[18px]" />
              </button>
            </div>
            <span className="text-xs text-(--store-muted)">Tối đa {limit.toLocaleString('vi-VN')} sản phẩm có sẵn</span>
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 sm:gap-4">
          <button type="submit" value="cart" disabled={busy} className={`${purchaseButton} bg-(--store-primary) text-white shadow-md hover:bg-(--store-primary-hover)`}>
            {action === 'cart' ? <Spinner /> : <StoreIcon name="cart" className="size-5" />} Thêm vào giỏ hàng
          </button>
          <button type="submit" value="checkout" title="Thêm vào giỏ và chuyển đến trang thanh toán" disabled={busy} className={`${purchaseButton} bg-white text-(--store-primary) shadow-xs hover:bg-(--store-soft)`}>
            {action === 'checkout' && <Spinner />} Mua ngay
          </button>
        </div>
      </form>
      {message && (
        <Alert tone={message.tone}>
          {message.text}
          {message.tone === 'success' && <Link to="/cart" className="ml-2 font-semibold underline">Xem giỏ hàng</Link>}
        </Alert>
      )}
    </div>
  )
}
