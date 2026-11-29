import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { AppRoutes } from '../../App'
import { setAccessToken, type CatalogProductCard, type CatalogProductDetail } from '../../shared/api/client'

const product: CatalogProductCard = {
  id: 'book-1', name: 'Test Book', brand: null, price: 125000, in_stock: true, image_url: null,
  shop: { id: 'shop-1', name: 'Test Shop', province: { code: '01', name: 'Hà Nội' } },
}

// Catalog công khai đã chuyển sang /api/v2 (giá là Money, tình trạng hàng trong availability, phân trang next_page).
const productV2 = {
  ...product, price: { amount: product.price, currency: 'VND' }, availability: { in_stock: true, quantity: null },
}
const pageV2 = (items: unknown[], next_page: number | null = null) => ({ items, page: 1, next_page })

function renderCatalog(path: string, catalogResponse: (url: string) => Response) {
  const fetch = vi.fn(async (url: string) => {
    if (url === '/api/v1/auth/tokens') return Response.json({}, { status: 401 })
    if (url === '/api/v1/categories' || url === '/api/v1/provinces') return Response.json([])
    return catalogResponse(url)
  })
  vi.stubGlobal('fetch', fetch)
  render(<MemoryRouter initialEntries={[path]}><AppRoutes /></MemoryRouter>)
  return fetch
}

afterEach(() => {
  vi.unstubAllGlobals()
  setAccessToken(null)
})

it('opens a product from the public catalog and preserves the filters on return', async () => {
  const user = userEvent.setup()
  const query = 'q=Book&sort=price-asc'
  const detail: CatalogProductDetail = {
    id: product.id, name: product.name, brand: product.brand, price: product.price,
    in_stock: true, available_quantity: 4, shop: product.shop, description: 'A test product description', images: [],
    category: { name: 'Sách', slug: 'sach' }, parent_category: null,
    reviews: { average: null, count: 0, recent: [] },
  }
  renderCatalog(`/products?${query}`, (url) => {
    if (url === `/api/v2/products?${query}`) return Response.json(pageV2([productV2]))
    if (url === `/api/v2/products/${product.id}`) {
      const { price, in_stock, available_quantity, ...rest } = detail
      return Response.json({ ...rest, price: { amount: price, currency: 'VND' }, availability: { in_stock, quantity: available_quantity } })
    }
    if (url.startsWith(`/api/v1/products/${product.id}/similar`)) {
      return Response.json({ request_id: 'r1', placement: 'similar', source: 'model', fallback_reason: null, model_version: 'attributes-v1', items: [], computed_at: null })
    }
    return Response.json({}, { status: 404 })
  })

  await user.click(await screen.findByRole('link', { name: /Test Book/ }))
  expect(await screen.findByRole('heading', { name: 'Test Book', level: 1 })).toBeInTheDocument()
  expect(screen.getByText(detail.description!)).toBeInTheDocument()
  expect(await screen.findByText('Còn 4 sản phẩm')).toBeInTheDocument()
  expect(await screen.findByText('Chưa có sản phẩm tương tự còn hàng.')).toBeInTheDocument()
  await user.click(screen.getByRole('link', { name: 'Quay lại danh sách sản phẩm' }))
  expect(await screen.findByRole('link', { name: /Test Book/ })).toBeInTheDocument()
})

it('retries a failed product request and displays the returned products', async () => {
  const user = userEvent.setup()
  let available = false
  const fetch = renderCatalog('/products', (url) => {
    if (url !== '/api/v2/products') return Response.json({}, { status: 404 })
    return available
      ? Response.json(pageV2([productV2]))
      : Response.json({}, { status: 503 })
  })
  await screen.findByRole('alert')
  available = true

  await user.click(screen.getByRole('button', { name: 'Thử lại' }))
  expect(await screen.findByRole('link', { name: /Test Book/ })).toBeInTheDocument()
  expect(fetch.mock.calls.filter(([url]) => url === '/api/v2/products')).toHaveLength(2)
})
