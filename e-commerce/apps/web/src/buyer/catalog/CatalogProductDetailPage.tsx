import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { flush, sessionId, track } from '../../shared/analytics/tracker'
import { useAuth } from '../../shared/auth/AuthContext'
import { Link, useLocation, useParams } from 'react-router-dom'
import { ApiError, api, type Cart, type CatalogProductDetail, type ProductReviewSummary, type Review } from '../../shared/api/client'
import { BuyerStoreLayout } from '../../shared/layout/BuyerStoreLayout'
import { StoreIcon } from '../../shared/layout/StoreIcon'
import { AddToCart } from '../commerce/AddToCart'
import { BuyerEmptyState, BuyerLoading, BuyerRequestError } from '../BuyerFeedback'
import { buyerErrorMessage, useBuyerRequest } from '../useBuyerRequest'
import { ProductPhoto, productPrice } from './catalogUi'

const eyebrow = 'text-xs font-semibold tracking-[0.08em] text-(--store-primary) uppercase'
const sectionHeading = 'text-xl leading-8 font-semibold tracking-tight sm:text-2xl'
const sectionBorder = 'mt-8 border-t border-(--store-outline) pt-8 lg:mt-10 lg:pt-10'
const sectionLink = 'inline-flex items-center gap-1.5 rounded-sm text-sm font-semibold text-(--store-primary) hover:underline'
const reviewScore = new Intl.NumberFormat('vi-VN', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
const reviewDate = new Intl.DateTimeFormat('vi-VN', { dateStyle: 'medium' })

function categoryHref(slug: string) {
  return `/products?${new URLSearchParams({ category: slug })}`
}

export default function CatalogProductDetailPage() {
  const { productId = '' } = useParams()
  const { state, hash } = useLocation()
  const [cart, setCart] = useState<Cart>()
  const search = typeof state?.catalogSearch === 'string' ? state.catalogSearch : ''
  const back = search ? `/products?${search}` : '/products'

  useEffect(() => {
    if (!hash) window.scrollTo(0, 0)
  }, [productId, hash])

  return (
    <BuyerStoreLayout storefront cart={cart}>
      <div className="mx-auto w-full max-w-7xl px-4 py-6 sm:py-10 lg:px-8">
        <ProductDetail key={productId} id={productId} back={back} onAdded={setCart} />
      </div>
    </BuyerStoreLayout>
  )
}

function ProductDetail({ id, back, onAdded }: { id: string; back: string; onAdded: (cart: Cart) => void }) {
  const load = useCallback(() => api.catalogProduct(id), [id])
  const { state, retry } = useBuyerRequest(load)
  const product = state.status === 'ready' ? state.data : undefined

  return (
    <>
      <ProductBreadcrumbs back={back} product={product} />
      {state.status === 'loading' && <BuyerLoading label="Đang tải chi tiết sản phẩm…" />}
      {state.status === 'error' && (
        state.error instanceof ApiError && [404, 422].includes(state.error.status)
          ? <BuyerEmptyState title="Sản phẩm không còn hiển thị" description="Sản phẩm đã ngừng bán hoặc đường dẫn không tồn tại." />
          : <BuyerRequestError message={buyerErrorMessage(state.error, 'Không tải được chi tiết sản phẩm.')} retry={retry} />
      )}
      {product && <ProductContent product={product} onAdded={onAdded} />}
    </>
  )
}

function ProductBreadcrumbs({ back, product }: { back: string; product?: CatalogProductDetail }) {
  return (
    <nav aria-label="Danh mục sản phẩm" className="mb-5 text-sm text-(--store-muted) sm:mb-6">
      <ol className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
        <li><Link to="/" className="rounded-sm hover:text-(--store-primary)">Trang chủ</Link></li>
        <li className="flex items-center gap-2">
          <span aria-hidden="true" className="text-[#8f706a]">/</span>
          <Link to={back} aria-label="Quay lại danh sách sản phẩm" className="rounded-sm hover:text-(--store-primary)">Sản phẩm</Link>
        </li>
        {product && (
          <>
            <li className="flex min-w-0 items-center gap-2">
              <span aria-hidden="true" className="text-[#8f706a]">/</span>
              <Link to={categoryHref(product.category.slug)} className="rounded-sm wrap-anywhere hover:text-(--store-primary)">{product.category.name}</Link>
            </li>
            <li aria-current="page" className="flex min-w-0 items-center gap-2 font-semibold text-(--store-ink)">
              <span aria-hidden="true" className="text-[#8f706a]">/</span>
              <span className="truncate" title={product.name}>{product.name}</span>
            </li>
          </>
        )}
      </ol>
    </nav>
  )
}

function ProductContent({ product, onAdded }: { product: CatalogProductDetail; onAdded: (cart: Cart) => void }) {
  const { shop, reviews, available_quantity: stock } = product

  useEffect(() => {
    // Lượt xem + thời gian ở lại trang: tín hiệu chính của gợi ý cá nhân hóa. Ghi khi rời trang (điều hướng trong
    // app hoặc đóng/tải lại tab). Bỏ qua lượt < 300 ms (lướt qua, hoặc StrictMode chạy cleanup ngay khi dev).
    const started = Date.now()
    let sent = false
    const send = () => {
      const dwell = Date.now() - started
      if (sent || dwell < 300) return
      sent = true
      track({ event_type: 'product_view', product_id: product.id, placement: 'product_detail', dwell_ms: dwell })
      flush()
    }
    window.addEventListener('pagehide', send)
    return () => { window.removeEventListener('pagehide', send); send() }
  }, [product.id])

  return (
    <article>
      <div className="grid items-start gap-6 lg:grid-cols-12 lg:gap-10">
        <Gallery images={product.images} name={product.name} />

        <div className="min-w-0 space-y-6 lg:sticky lg:top-24 lg:col-span-5">
          <div className="space-y-2">
            <div className={`flex flex-wrap items-center gap-x-2 ${eyebrow}`}>
              {product.parent_category && (
                <>
                  <Link className="rounded-sm wrap-anywhere hover:underline" to={categoryHref(product.parent_category.slug)}>{product.parent_category.name}</Link>
                  <span aria-hidden="true">•</span>
                </>
              )}
              <Link className="rounded-sm wrap-anywhere hover:underline" to={categoryHref(product.category.slug)}>{product.category.name}</Link>
            </div>
            <h1 className="text-2xl leading-8 font-bold tracking-tight wrap-anywhere sm:text-[32px] sm:leading-10">{product.name}</h1>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 pt-1 text-sm">
              <a href="#danh-gia" className="inline-flex flex-wrap items-center gap-x-2 gap-y-1 rounded-sm text-(--store-muted) hover:text-(--store-primary)">
                {reviews.average !== null && (
                  <>
                    <Stars rating={reviews.average} />
                    <span className="font-semibold text-(--store-ink)">{reviewScore.format(reviews.average)}</span>
                  </>
                )}
                <span>{reviews.count > 0 ? `${reviews.count.toLocaleString('vi-VN')} đánh giá` : 'Chưa có đánh giá'}</span>
              </a>
              <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${stock > 0 ? 'bg-[#6ffbbe]/40 text-[#006947]' : 'bg-(--store-soft) text-(--store-muted)'}`}>
                <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />
                {stock > 0 ? `Còn ${stock.toLocaleString('vi-VN')} sản phẩm` : 'Hết hàng'}
              </span>
            </div>
          </div>

          <p className="py-2 text-[28px] leading-9 font-bold tracking-tight wrap-anywhere text-(--store-primary) tabular-nums sm:text-[32px] sm:leading-10">{productPrice.format(product.price)}</p>

          <a href="#gian-hang" className="flex items-center gap-3 rounded-xl bg-(--store-soft) p-4 transition-colors hover:bg-(--store-soft-hover) sm:gap-4">
            <ShopAvatar name={shop.name} />
            <span className="min-w-0 flex-1">
              <span className="block text-base font-semibold wrap-anywhere">{shop.name} <span aria-hidden="true">•</span> {shop.province.name}</span>
              <span className="block text-xs text-(--store-muted)">Xem thông tin gian hàng</span>
            </span>
            <StoreIcon name="chevron" className="size-5 text-(--store-muted)" />
          </a>

          <AddToCart productId={product.id} limit={stock} onAdded={(cart, quantity) => {
            track({ event_type: 'add_to_cart', product_id: product.id, quantity, placement: 'product_detail' })
            onAdded(cart)
          }} />
        </div>
      </div>

      <DetailSection id="mo-ta" label="Chi tiết" title="Mô tả sản phẩm">
        <p className="leading-6 wrap-anywhere whitespace-pre-wrap text-(--store-muted)">{product.description?.trim() || 'Gian hàng chưa cung cấp mô tả cho sản phẩm này.'}</p>
        {product.brand && (
          <dl className="mt-4 rounded-xl bg-white p-4 shadow-xs">
            <dt className="text-sm font-semibold">Thương hiệu</dt>
            <dd className="mt-1 wrap-anywhere text-(--store-muted)">{product.brand}</dd>
          </dl>
        )}
      </DetailSection>

      <DetailSection id="gian-hang" label="Nhà bán hàng" title="Thông tin gian hàng">
        <div className="flex items-center gap-4 rounded-xl bg-white p-4 shadow-xs sm:p-6">
          <ShopAvatar name={shop.name} large />
          <div className="min-w-0">
            <h3 className="font-semibold wrap-anywhere">{shop.name}</h3>
            <p className="mt-1 text-sm wrap-anywhere text-(--store-muted)">Khu vực: {shop.province.name}</p>
          </div>
        </div>
      </DetailSection>

      <ProductReviews productId={product.id} reviews={reviews} />
      <SimilarProducts id={product.id} category={product.parent_category ?? product.category} />
    </article>
  )
}

function Gallery({ images, name }: Pick<CatalogProductDetail, 'images' | 'name'>) {
  const [selected, setSelected] = useState(0)

  return (
    <div className="min-w-0 space-y-3 sm:space-y-4 lg:col-span-7">
      <div className="group aspect-square overflow-hidden rounded-xl bg-white shadow-xs">
        <ProductPhoto key={selected} url={images[selected] ?? null} alt={`${name} — ảnh ${selected + 1}`} cover />
      </div>
      {images.length > 1 && (
        <div role="group" aria-label="Chọn ảnh sản phẩm" className="grid grid-cols-4 gap-2.5 sm:gap-4">
          {images.map((url, index) => (
            <button
              key={index}
              type="button"
              aria-label={`Xem ảnh ${index + 1}`}
              aria-pressed={selected === index}
              onClick={() => setSelected(index)}
              className="aspect-square cursor-pointer overflow-hidden rounded-xl bg-white shadow-xs transition hover:opacity-100 aria-pressed:opacity-100 aria-pressed:shadow-md aria-pressed:ring-2 aria-pressed:ring-(--store-primary) not-aria-pressed:opacity-75"
            >
              <ProductPhoto url={url} alt="" lazy cover />
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function ShopAvatar({ name, large = false }: { name: string; large?: boolean }) {
  const initials = name.trim().split(/\s+/).slice(-2).map((word) => Array.from(word)[0]).join('').toLocaleUpperCase('vi-VN')
  return <span aria-hidden="true" className={`grid shrink-0 place-items-center rounded-full bg-(--store-primary) font-semibold text-white ${large ? 'size-14 text-xl' : 'size-10 text-sm'}`}>{initials || 'EM'}</span>
}

function DetailSection({ id, label, title, headingExtra, children }: { id: string; label: string; title: string; headingExtra?: ReactNode; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className={`${sectionBorder} grid scroll-mt-28 items-start gap-4 md:scroll-mt-16 lg:grid-cols-12 lg:gap-10`}>
      <div className="min-w-0 lg:col-span-4">
        <p className={eyebrow}>{label}</p>
        <h2 id={`${id}-title`} className={`mt-1 ${sectionHeading}`}>{title}</h2>
        {headingExtra}
      </div>
      <div className="min-w-0 lg:col-span-8">{children}</div>
    </section>
  )
}

function Stars({ rating }: { rating: number }) {
  return (
    <span aria-hidden="true" className="inline-flex items-center gap-0.5 text-(--store-primary)">
      {Array.from({ length: 5 }, (_, index) => (
        <span key={index} className="relative block">
          <StoreIcon name="star" className="size-4" />
          <span className="absolute inset-y-0 left-0 overflow-hidden" style={{ width: `${Math.min(1, Math.max(0, rating - index)) * 100}%` }}>
            <StoreIcon name="star" className="size-4" filled />
          </span>
        </span>
      ))}
    </span>
  )
}

function ProductReviews({ productId, reviews }: { productId: string; reviews: ProductReviewSummary }) {
  const average = reviews.average
  const { user } = useAuth()
  const [items, setItems] = useState<Review[]>()
  const [cursor, setCursor] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string>()

  const loadMore = useCallback(async (after?: string | null) => {
    setLoading(true)
    setError(undefined)
    try {
      const page = await api.productReviews(productId, after ?? undefined)
      setItems((current) => (after ? [...(current ?? []), ...page.items] : page.items))
      setCursor(page.next_cursor)
    } catch (e) {
      setError(buyerErrorMessage(e, 'Không tải được đánh giá.'))
    } finally {
      setLoading(false)
    }
  }, [productId])

  useEffect(() => { if (reviews.count > 0) void loadMore(null) }, [loadMore, reviews.count])

  async function hide(review: Review) {
    try {
      await api.setReviewVisibility(review.id, 'hidden')
      setItems((current) => current?.filter((item) => item.id !== review.id))
    } catch (e) {
      setError(buyerErrorMessage(e, 'Không ẩn được đánh giá.'))
    }
  }

  const shown = items ?? reviews.recent.map((r) => ({
    id: r.id, product_id: productId, order_item_id: '', author: { full_name: r.author_name }, rating: r.rating,
    content: r.content, status: 'visible' as const, created_at: r.created_at, updated_at: r.created_at,
  }))

  return (
    <DetailSection
      id="danh-gia"
      label="Phản hồi"
      title="Đánh giá sản phẩm"
      headingExtra={average !== null && (
        <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl bg-(--store-soft) p-4 sm:p-6">
          <span className="text-4xl font-extrabold text-(--store-primary) tabular-nums sm:text-5xl" aria-label={`${reviewScore.format(average)} trên 5 sao`}>{reviewScore.format(average)}</span>
          <div className="space-y-1">
            <Stars rating={average} />
            <p className="text-sm text-(--store-muted)">Dựa trên {reviews.count.toLocaleString('vi-VN')} đánh giá</p>
          </div>
        </div>
      )}
    >
      {shown.length ? (
        <>
          <ul className="space-y-4">
            {shown.map((review) => (
              <li key={review.id} className="space-y-2 rounded-xl bg-white p-4 shadow-xs sm:p-6">
                <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
                  <p className="font-semibold wrap-anywhere">{review.author.full_name} <span className="text-xs font-normal text-[#006947]">· Đã mua hàng</span></p>
                  <time dateTime={review.created_at} className="text-xs text-(--store-muted)">{reviewDate.format(new Date(review.created_at))}</time>
                </div>
                <div className="flex items-center">
                  <span className="sr-only">{review.rating} trên 5 sao</span>
                  <Stars rating={review.rating} />
                </div>
                {review.content?.trim() && <p className="text-sm leading-5 wrap-anywhere whitespace-pre-wrap text-(--store-muted)">{review.content}</p>}
                {user?.role === 'admin' && (
                  <button type="button" onClick={() => void hide(review)} className="text-xs font-semibold text-(--store-primary) hover:underline">
                    Ẩn đánh giá này
                  </button>
                )}
              </li>
            ))}
          </ul>
          {error && <p role="alert" className="mt-3 text-sm text-[#ba1a1a]">{error}</p>}
          {cursor && (
            <button type="button" disabled={loading} onClick={() => void loadMore(cursor)}
              className="mt-4 min-h-10 rounded-lg bg-white px-4 text-sm font-semibold shadow-xs hover:bg-(--store-soft) disabled:opacity-60">
              {loading ? 'Đang tải…' : 'Xem thêm đánh giá'}
            </button>
          )}
        </>
      ) : <p className="rounded-xl bg-white p-4 text-sm text-(--store-muted) shadow-xs sm:p-6">Sản phẩm này chưa có đánh giá.</p>}
    </DetailSection>
  )
}

/** Sản phẩm tương tự (GET /products/{id}/similar): cùng danh mục, thương hiệu, tên và tầm giá. */
function SimilarProducts({ id, category }: { id: string; category: CatalogProductDetail['category'] }) {
  const slug = category.slug
  const load = useCallback(() => api.similarProducts(id, { limit: 4, sessionId: sessionId() }), [id])
  const { state, retry } = useBuyerRequest(load)
  const list = state.status === 'ready' ? state.data : undefined

  useEffect(() => {
    list?.items.forEach((item, position) =>
      track({ event_type: 'impression', product_id: item.id, rec_request_id: list.request_id, placement: 'similar', position }))
  }, [list])

  return (
    <section aria-labelledby="related-products-title" className={sectionBorder}>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-3 sm:mb-6">
        <div>
          <p className={eyebrow}>Gợi ý</p>
          <h2 id="related-products-title" className={`mt-1 ${sectionHeading}`}>Sản phẩm tương tự</h2>
        </div>
        <Link to={categoryHref(slug)} className={sectionLink}>Xem tất cả <StoreIcon name="arrow" className="size-[18px]" /></Link>
      </div>
      {state.status === 'loading' && <BuyerLoading label="Đang tải sản phẩm tương tự…" />}
      {state.status === 'error' && <BuyerRequestError message="Không tải được sản phẩm tương tự." retry={retry} />}
      {list && (list.items.length ? (
        <ul className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4 lg:gap-6">
          {list.items.map((item, position) => (
            <li key={item.id} className="min-w-0">
              <Link to={`/products/${item.id}`}
                onClick={() => track({ event_type: 'click', product_id: item.id, rec_request_id: list.request_id, placement: 'similar', position })}
                className="group flex h-full flex-col gap-2 rounded-xl bg-white p-3 shadow-xs transition hover:shadow-md sm:p-4">
                <div className="aspect-square overflow-hidden rounded-lg bg-(--store-soft)"><ProductPhoto url={item.image_url} alt="" lazy cover /></div>
                <h3 className="line-clamp-2 text-sm font-semibold wrap-anywhere transition-colors group-hover:text-(--store-primary) sm:text-base">{item.name}</h3>
                <p className="mt-auto font-semibold wrap-anywhere text-(--store-primary) tabular-nums sm:text-xl">{productPrice.format(item.price)}</p>
              </Link>
            </li>
          ))}
        </ul>
      ) : <p className="rounded-xl bg-white p-4 text-sm text-(--store-muted) shadow-xs sm:p-6">Chưa có sản phẩm tương tự còn hàng.</p>)}
    </section>
  )
}
