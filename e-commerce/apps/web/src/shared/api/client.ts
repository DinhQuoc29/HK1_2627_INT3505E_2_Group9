/** Client gọi API /api/v1 (catalog công khai dùng /api/v2). Access token chỉ giữ trong bộ nhớ; refresh token là cookie HttpOnly. */

export type User = {
  id: string
  email: string
  full_name: string
  role: 'buyer' | 'seller' | 'admin'
  created_at: string
  providers: string[] // nhà cung cấp OAuth đã liên kết
  has_password: boolean // false: tài khoản chỉ đăng nhập bằng Google
  email_verified: boolean // cần để đăng ký bán hàng
}
export type Provider = 'google' | 'facebook'
export type PrivacyPreference = { personalization_enabled: boolean }
export type AuthPayload = { access_token: string; token_type: 'Bearer'; expires_in: number; user: User }
export type Province = { code: string; name: string }
export type ApplicationStatus = 'pending' | 'approved' | 'rejected'
export type SellerApplication = {
  id: string; shop_name: string; province_code: string; province_name: string
  status: ApplicationStatus; reject_reason: string | null; created_at: string; reviewed_at: string | null
}
export type AdminSellerApplication = SellerApplication & { applicant_id: string; applicant_email: string; applicant_name: string }
export type AdminSellerApplicationPage = { items: AdminSellerApplication[]; next_cursor: string | null }
export type Shop = { id: string; name: string; province: Province; created_at: string }
export type ShopStatistics = {
  total_orders: number
  orders_by_status: Record<OrderStatus, number>
  captured_orders: number
  recorded_revenue_vnd: string
}
export type ProductCategory = { id: string; name: string; parent_name: string }
export type ProductStatus = 'active' | 'inactive'
export type ProductInput = {
  name: string
  brand: string | null
  description: string
  category_id: string
  price: number
  quantity: number
  images: string[]
}
export type SellerProduct = Omit<ProductInput, 'description'> & {
  id: string
  description: string | null
  category_name: string
  status: ProductStatus
}
export type SellerProductPage = { items: SellerProduct[]; has_more: boolean }

export type CatalogCategory = { name: string; slug: string }
export type CatalogCategoryGroup = CatalogCategory & { children: CatalogCategory[] }
export type CatalogProduct = {
  id: string
  name: string
  brand: string | null
  price: number
  in_stock: boolean
  shop: Pick<Shop, 'id' | 'name' | 'province'>
}
export type CatalogProductCard = CatalogProduct & { image_url: string | null }
export type CatalogProductPage = { items: CatalogProductCard[]; has_more: boolean }
export type ProductReviewSummary = {
  average: number | null
  count: number
  recent: { id: string; author_name: string; rating: number; content: string | null; created_at: string }[]
}
export type CatalogProductDetail = CatalogProduct & {
  available_quantity: number
  description: string | null
  images: string[]
  category: CatalogCategory
  parent_category: CatalogCategory | null
  reviews: ProductReviewSummary
}

export type CartLine = {
  product_id: string
  name: string
  image_url: string | null
  quantity: number
  is_active: boolean
  available_quantity: number
  price_changed: boolean
  unit_price_vnd: string
  line_total_vnd: string
}
export type Cart = {
  groups: { shop: CatalogProduct['shop']; items: CartLine[]; subtotal_vnd: string }[]
  subtotal_vnd: string
}
export type OrderStatus = 'pending_payment' | 'paid' | 'shipping' | 'completed' | 'cancelled'
export type Order = {
  id: string
  checkout_id: string
  shop: { id: string; name: string }
  status: OrderStatus
  total_amount: number
  shipping: { name: string; phone: string; address: string }
  items: {
    id: string
    product_id: string
    product_name: string
    unit_price: number
    quantity: number
    line_total: number
    has_review: boolean
  }[]
  created_at: string
  paid_at: string | null
  shipped_at: string | null
  completed_at: string | null
  cancelled_at: string | null
  cancelled_by: 'buyer' | 'seller' | null
  refunded_amount?: number
}
export type OrderPage = { items: Order[]; next_cursor: string | null }
export type SellerOrder = Order
export type SellerOrderPage = OrderPage
export type CheckoutRequest = {
  items: { product_id: string; quantity: number; expected_unit_price: number }[]
  shipping: Order['shipping']
}
export type CheckoutResult = {
  id: string
  total_amount: number
  created_at: string
  orders: Order[]
  payment: {
    id: string
    status: 'pending' | 'succeeded' | 'failed' | 'cancelled'
    amount: number
    allocations: { order_id: string; amount: number; status: 'captured' | 'refunded' }[]
  }
}
export type FallbackReason = 'cold_start' | 'personalization_off' | 'guest' | 'model_error' | 'timeout' | 'stale_model'
export type RecommendationItem = CatalogProductCard & { score: number }
export type RecommendationList = {
  request_id: string
  placement: 'home' | 'similar' | 'popular' | 'new_user'
  source?: 'model' | 'popular'
  fallback_reason?: FallbackReason | null
  model_version?: string | null
  items: RecommendationItem[]
  computed_at: string | null
}
export type ClientEvent = {
  client_event_id: string
  event_type: 'click' | 'product_view' | 'search' | 'filter' | 'impression' | 'view_review' | 'add_to_cart' | 'remove_from_cart'
  occurred_at?: string
  product_id?: string
  category?: string
  rec_request_id?: string
  placement?: 'home' | 'similar' | 'popular' | 'new_user' | 'search' | 'category' | 'cart' | 'product_detail' | 'other'
  position?: number
  search_query?: string
  filters?: Record<string, unknown>
  dwell_ms?: number
  quantity?: number
}
export type Review = {
  id: string
  product_id: string
  order_item_id: string
  author: { full_name: string }
  rating: number
  content: string | null
  status: 'visible' | 'hidden'
  created_at: string
  updated_at: string
}
export type ReviewPage = { items: Review[]; next_cursor: string | null }
export type AdminCategory = {
  id: string; name: string; slug: string; level: 1 | 2; parent_id: string | null
  product_count: number; child_count: number; updated_at: string
}
export type Inventory = { product_id: string; quantity: number; updated_at: string }

// Biểu diễn catalog v2 (Money, availability, next_page) — client chuyển về kiểu nội bộ để UI không phụ thuộc phiên bản.
type MoneyAmount = { amount: number; currency: string }
type ProductCardV2 = Omit<CatalogProductCard, 'price' | 'in_stock'> & { price: MoneyAmount; availability: { in_stock: boolean; quantity: number | null } }
type ProductPageV2 = { items: ProductCardV2[]; page: number; next_page: number | null }
type ProductDetailV2 = Omit<CatalogProductDetail, 'price' | 'in_stock' | 'available_quantity'> & {
  price: MoneyAmount; availability: { in_stock: boolean; quantity: number | null }
}
const fromCardV2 = ({ price, availability, ...rest }: ProductCardV2): CatalogProductCard =>
  ({ ...rest, price: price.amount, in_stock: availability.in_stock })
const fromDetailV2 = ({ price, availability, ...rest }: ProductDetailV2): CatalogProductDetail =>
  ({ ...rest, price: price.amount, in_stock: availability.in_stock, available_quantity: availability.quantity ?? 0 })

export type Role = User['role']
export type AdminUser = { id: string; email: string; full_name: string; role: Role; status: 'active' | 'suspended'; created_at: string; has_shop: boolean }
export type AdminUserPage = { items: AdminUser[]; next_cursor: string | null }
export type AdminUserQuery = { q?: string; role?: Role | ''; status?: 'active' | 'suspended' | ''; cursor?: string; limit?: number }
export type FieldError = { field: string; message: string }

/** Lỗi problem+json (RFC 9457) từ backend, hoặc lỗi mạng (status = 0). */
export class ApiError extends Error {
  constructor(
    public status: number,
    public slug: string,
    message: string,
    public errors: FieldError[] = [],
    public retryAfter?: number,
  ) {
    super(message)
  }
}

let accessToken: string | null = null
export const setAccessToken = (t: string | null) => { accessToken = t }
export const getAccessToken = () => accessToken

const BASE = '/api/v1'
/** Đường dẫn bắt đầu bằng /api/ là tuyệt đối (vd. /api/v2/...), còn lại nối sau /api/v1. */
const url = (path: string) => (path.startsWith('/api/') ? path : BASE + path)

async function parse(res: Response): Promise<unknown> {
  if (res.status === 204) return null
  const text = await res.text()
  return text ? JSON.parse(text) : null
}

async function request<T>(method: string, path: string, body?: unknown, auth = false, headers?: Record<string, string>): Promise<T> {
  let res: Response
  try {
    res = await fetch(url(path), {
      method,
      credentials: 'same-origin',
      // Lô sự kiện vẫn được gửi khi người dùng đóng tab.
      ...(path === '/events' ? { keepalive: true } : {}),
      headers: {
        ...headers,
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...(auth && accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError(0, 'network', 'Không kết nối được máy chủ. Kiểm tra mạng và thử lại.')
  }
  if (res.ok) {
    try {
      const data = await parse(res)
      if (data === null && res.status !== 204) throw new Error('Missing response body')
      return data as T
    } catch {
      throw new ApiError(0, 'invalid-response', 'Máy chủ trả về dữ liệu không hợp lệ. Vui lòng thử lại.')
    }
  }
  const data = (await parse(res).catch(() => null)) as Record<string, unknown> | null
  const retry = Number(res.headers.get('Retry-After'))
  throw new ApiError(
    res.status,
    String(data?.type ?? '').replace('/problems/', '') || 'error',
    String(data?.detail ?? 'Đã có lỗi xảy ra, vui lòng thử lại.'),
    (data?.errors as FieldError[] | undefined) ?? [],
    Number.isFinite(retry) && retry > 0 ? retry : undefined,
  )
}

// Refresh token bị xoay vòng nên các lần gọi đồng thời phải dùng chung MỘT request
// (nếu không, request thứ hai mang token cũ sẽ bị từ chối và xóa cookie mới).
let refreshInFlight: Promise<AuthPayload> | null = null
const refreshOnce = () => {
  refreshInFlight ??= request<AuthPayload>('POST', '/auth/tokens').finally(() => { refreshInFlight = null })
  return refreshInFlight
}

// AuthContext đăng ký để biết khi nào token được làm mới hoặc phiên hết hạn hẳn.
type SessionHandlers = { onRefreshed: (p: AuthPayload) => void; onExpired: () => void }
let handlers: SessionHandlers | null = null
export const setSessionHandlers = (h: SessionHandlers | null) => { handlers = h }

const RECOVERABLE = new Set(['token-expired', 'missing-token', 'invalid-token'])

/** Gọi API cần đăng nhập: access token hết hạn (15 phút) thì tự refresh một lần rồi thử lại. */
async function authed<T>(method: string, path: string, body?: unknown, headers?: Record<string, string>): Promise<T> {
  try {
    return await request<T>(method, path, body, true, headers)
  } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 401) throw e
    if (!RECOVERABLE.has(e.slug)) { handlers?.onExpired(); throw e } // vd phiên đã bị thu hồi
    let payload: AuthPayload
    try { payload = await refreshOnce() } catch { handlers?.onExpired(); throw e }
    setAccessToken(payload.access_token)
    handlers?.onRefreshed(payload)
    return request<T>(method, path, body, true, headers)
  }
}

/** Endpoint công khai nhưng cá nhân hóa khi có phiên: gửi token nếu đang đăng nhập (tự refresh khi hết hạn). */
function maybeAuthed<T>(method: string, path: string, body?: unknown, headers?: Record<string, string>): Promise<T> {
  return accessToken ? authed<T>(method, path, body, headers) : request<T>(method, path, body, false, headers)
}

const qs = (params: Record<string, string | number | undefined | null>) => {
  const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '').map(([k, v]) => [k, String(v)]))
  return query.size ? `?${query}` : ''
}

export const api = {
  register: (b: { email: string; password: string; full_name: string }) => request<AuthPayload>('POST', '/users', b),
  login: (b: { email: string; password: string }) => request<AuthPayload>('POST', '/auth/sessions', b),
  loginWithGoogle: (credential: string) => request<AuthPayload>('POST', '/auth/sessions/google', { credential }),
  loginWithFacebook: (access_token: string) => request<AuthPayload>('POST', '/auth/sessions/facebook', { access_token }),
  refresh: refreshOnce,
  logout: () => request<null>('DELETE', '/auth/sessions/current', undefined, true),
  me: () => authed<User>('GET', '/users/me'),
  updateProfile: (full_name: string) => authed<User>('PATCH', '/users/me', { full_name }),
  privacyPreference: () => authed<PrivacyPreference>('GET', '/users/me/privacy-settings'),
  setPrivacyPreference: (personalization_enabled: boolean) =>
    authed<PrivacyPreference>('PUT', '/users/me/privacy-settings', { personalization_enabled }),
  linkIdentity: (provider: Provider, credential: string) => authed<User>('POST', '/users/me/identities', { provider, credential }),
  provinces: () => request<Province[]>('GET', '/provinces'),
  catalogCategories: () => request<CatalogCategoryGroup[]>('GET', '/categories'),
  catalogProducts: async (query: URLSearchParams): Promise<CatalogProductPage> => {
    const page = await request<ProductPageV2>('GET', `/api/v2/products${query.size ? `?${query}` : ''}`)
    return { items: page.items.map(fromCardV2), has_more: page.next_page !== null }
  },
  catalogProduct: async (id: string): Promise<CatalogProductDetail> =>
    fromDetailV2(await request<ProductDetailV2>('GET', `/api/v2/products/${encodeURIComponent(id)}`)),
  homeRecommendations: (params: { limit?: number; max_price?: number; sessionId?: string } = {}) =>
    maybeAuthed<RecommendationList>('GET', `/recommendations/home${qs({ limit: params.limit, max_price: params.max_price })}`,
      undefined, params.sessionId ? { 'X-Session-Id': params.sessionId } : undefined),
  popularProducts: (params: { limit?: number; max_price?: number; category?: string; sessionId?: string } = {}) =>
    maybeAuthed<RecommendationList>('GET', `/recommendations/popular${qs({ limit: params.limit, max_price: params.max_price, category: params.category })}`,
      undefined, params.sessionId ? { 'X-Session-Id': params.sessionId } : undefined),
  similarProducts: (id: string, params: { limit?: number; sessionId?: string } = {}) =>
    maybeAuthed<RecommendationList>('GET', `/products/${encodeURIComponent(id)}/similar${qs({ limit: params.limit })}`,
      undefined, params.sessionId ? { 'X-Session-Id': params.sessionId } : undefined),
  sendEvents: (events: ClientEvent[], sessionId: string) =>
    maybeAuthed<{ received: number; stored: number }>('POST', '/events', { events }, { 'X-Session-Id': sessionId }),
  productReviews: (id: string, cursor?: string, limit = 5) =>
    request<ReviewPage>('GET', `/products/${encodeURIComponent(id)}/reviews${qs({ cursor, limit })}`),
  myReviews: (cursor?: string) => authed<ReviewPage>('GET', `/users/me/reviews${qs({ cursor })}`),
  createReview: (orderItemId: string, body: { rating: number; content?: string | null }) =>
    authed<Review>('POST', `/order-items/${encodeURIComponent(orderItemId)}/review`, body),
  editReview: (id: string, body: { rating?: number; content?: string | null }) =>
    authed<Review>('PATCH', `/reviews/${encodeURIComponent(id)}`, body),
  removeReview: (id: string) => authed<null>('DELETE', `/reviews/${encodeURIComponent(id)}`),
  setReviewVisibility: (id: string, status: 'visible' | 'hidden') =>
    authed<Review>('PUT', `/reviews/${encodeURIComponent(id)}/visibility`, { status }),
  adminCategories: () => authed<AdminCategory[]>('GET', '/admin/categories'),
  adminCreateCategory: (body: { name: string; slug?: string; parent_id?: string | null }) =>
    authed<AdminCategory>('POST', '/admin/categories', body),
  adminUpdateCategory: (id: string, body: { name?: string; parent_id?: string | null }) =>
    authed<AdminCategory>('PATCH', `/admin/categories/${encodeURIComponent(id)}`, body),
  adminDeleteCategory: (id: string) => authed<null>('DELETE', `/admin/categories/${encodeURIComponent(id)}`),
  inventory: (productId: string) => authed<Inventory>('GET', `/products/${encodeURIComponent(productId)}/inventory`),
  setInventory: (productId: string, quantity: number) =>
    authed<Inventory>('PUT', `/products/${encodeURIComponent(productId)}/inventory`, { quantity }),
  cart: () => authed<Cart>('GET', '/cart'),
  addCartItem: (product_id: string, quantity: number) => authed<Cart>('POST', '/cart/items', { product_id, quantity }),
  changeCartItem: (id: string, quantity: number) =>
    authed<Cart>('PATCH', `/cart/items/${encodeURIComponent(id)}`, { quantity }),
  removeCartItem: (id: string) => authed<Cart>('DELETE', `/cart/items/${encodeURIComponent(id)}`),
  confirmCheckout: (key: string, body: CheckoutRequest) =>
    authed<CheckoutResult>('POST', '/checkouts', body, { 'Idempotency-Key': key }),
  checkoutResult: (id: string) => authed<CheckoutResult>('GET', `/checkouts/${encodeURIComponent(id)}`),
  recoverCheckout: (key: string) =>
    authed<CheckoutResult>('GET', `/checkouts?${new URLSearchParams({ confirmation_key: key })}`),
  buyerOrders: ({ status, cursor, limit }: { status?: OrderStatus; cursor?: string; limit?: number } = {}) => {
    const query = new URLSearchParams()
    if (status) query.set('status', status)
    if (cursor) query.set('cursor', cursor)
    if (limit !== undefined) query.set('limit', String(limit))
    return authed<OrderPage>('GET', `/orders${query.size ? `?${query}` : ''}`)
  },
  order: (id: string) => authed<Order>('GET', `/orders/${encodeURIComponent(id)}`),
  cancelOrder: (id: string) => authed<Order>('POST', `/orders/${encodeURIComponent(id)}/cancellation`),
  applySeller: (b: { name: string; province_code: string }) => authed<SellerApplication>('POST', '/seller-applications', b),
  myApplication: () => authed<SellerApplication>('GET', '/seller-applications/me'),
  adminApplications: (query: { status?: ApplicationStatus | ''; cursor?: string; limit?: number }) => {
    const qs = new URLSearchParams(Object.entries(query).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]))
    return authed<AdminSellerApplicationPage>('GET', `/admin/seller-applications${qs.size ? `?${qs}` : ''}`)
  },
  approveApplication: (id: string) => authed<AdminSellerApplication>('POST', `/admin/seller-applications/${id}/approval`),
  rejectApplication: (id: string, reason: string) => authed<AdminSellerApplication>('POST', `/admin/seller-applications/${id}/rejection`, { reason }),
  resendVerification: () => authed<{ status: string }>('POST', '/auth/email-verifications'),
  confirmEmail: (token: string) => request<null>('POST', '/auth/email-verifications/confirmation', { token }),
  forgotPassword: (email: string) => request<{ status: string }>('POST', '/auth/password-resets', { email }),
  resetPassword: (token: string, new_password: string) => request<null>('POST', '/auth/password-resets/confirmation', { token, new_password }),
  myShop: () => authed<Shop>('GET', '/shops/me'),
  updateMyShop: (body: { name: string; province_code: string }) => authed<Shop>('PUT', '/shops/me', body),
  shopStatistics: () => authed<ShopStatistics>('GET', '/shops/me/statistics'),
  sellerProductCategories: () => authed<ProductCategory[]>('GET', '/shops/me/product-categories'),
  sellerProducts: ({ q, status, page }: { q: string; status: ProductStatus | ''; page: number }) => {
    const query = new URLSearchParams({ page: String(page) })
    if (q) query.set('q', q)
    if (status) query.set('status', status)
    return authed<SellerProductPage>('GET', `/shops/me/products?${query}`)
  },
  addSellerProduct: (product: ProductInput) => authed<SellerProduct>('POST', '/shops/me/products', product),
  updateSellerProduct: (id: string, product: ProductInput) => authed<SellerProduct>('PUT', `/shops/me/products/${encodeURIComponent(id)}`, product),
  changeSellerProductStatus: (id: string, status: ProductStatus) =>
    authed<SellerProduct>('PATCH', `/shops/me/products/${encodeURIComponent(id)}/status`, { status }),
  sellerOrders: ({ status, cursor }: { status?: OrderStatus; cursor?: string } = {}) => {
    const query = new URLSearchParams()
    if (status) query.set('status', status)
    if (cursor) query.set('cursor', cursor)
    return authed<SellerOrderPage>('GET', `/shops/me/orders${query.size ? `?${query}` : ''}`)
  },
  shipSellerOrder: (id: string) => authed<SellerOrder>('POST', `/orders/${encodeURIComponent(id)}/shipment`),
  completeSellerOrder: (id: string) => authed<SellerOrder>('POST', `/orders/${encodeURIComponent(id)}/completion`),
  changePassword: (b: { current_password?: string; new_password: string }) => authed<null>('PUT', '/users/me/password', b),
  adminUsers: (query: AdminUserQuery) => {
    const qs = new URLSearchParams(Object.entries(query).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]))
    return authed<AdminUserPage>('GET', `/admin/users${qs.size ? `?${qs}` : ''}`)
  },
  adminUpdateUser: (id: string, b: { role?: 'buyer' | 'admin'; status?: 'active' | 'suspended' }) => authed<AdminUser>('PATCH', `/admin/users/${id}`, b),
  unlinkIdentity: (provider: Provider) => authed<null>('DELETE', `/users/me/identities/${provider}`),
}
