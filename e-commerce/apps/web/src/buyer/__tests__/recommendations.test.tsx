import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { AppRoutes } from '../../App'
import { setAccessToken } from '../../shared/api/client'

const card = (id: string, price: number) => ({
  id, name: `Sản phẩm ${id}`, brand: null, price, in_stock: true, image_url: null, score: 0.5,
  shop: { id: 's1', name: 'Shop A', province: { code: '01', name: 'Hà Nội' } },
})
const list = (placement: string, items: unknown[], extra: object = {}) =>
  ({ request_id: `req-${placement}`, placement, items, computed_at: null, ...extra })

function setup(home: (url: string) => object) {
  const calls: string[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    calls.push(url)
    if (url === '/api/v1/auth/tokens') return Response.json({}, { status: 401 })
    if (url === '/api/v1/categories') return Response.json([])
    if (url.startsWith('/api/v1/recommendations/home')) return Response.json(home(url))
    if (url.startsWith('/api/v1/recommendations/popular')) return Response.json(list('popular', [card('pop1', 99000)]))
    return Response.json({}, { status: 404 })
  }))
  render(<MemoryRouter initialEntries={['/']}><AppRoutes /></MemoryRouter>)
  return calls
}

afterEach(() => { vi.unstubAllGlobals(); setAccessToken(null) })

it('khách thấy gợi ý phổ biến kèm lời nhắc đăng nhập và mục Đang thịnh hành', async () => {
  setup(() => list('home', [card('a', 150000)], { source: 'popular', fallback_reason: 'guest' }))
  expect(await screen.findByText(/Đăng nhập để nhận gợi ý theo sở thích/)).toBeInTheDocument()
  const featured = screen.getByRole('region', { name: 'Sản phẩm phù hợp ngân sách' })
  expect(await within(featured).findByRole('link', { name: /Sản phẩm a/ })).toHaveAttribute('href', '/products/a')
  const popular = screen.getByRole('region', { name: 'Đang thịnh hành' })
  expect(await within(popular).findByRole('link', { name: /Sản phẩm pop1/ })).toBeInTheDocument()
})

it('chọn ngân sách thì gọi lại gợi ý với max_price và chỉ hiện món trong ngân sách', async () => {
  const calls = setup((url) => (url.includes('max_price=200000')
    ? list('home', [card('re', 120000)], { source: 'model', fallback_reason: null, model_version: 'content-v1' })
    : list('home', [card('dat', 900000)], { source: 'model', fallback_reason: null, model_version: 'content-v1' })))
  expect(await screen.findByRole('link', { name: /Sản phẩm dat/ })).toBeInTheDocument()
  expect(screen.getByText('Dành riêng cho bạn')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Tới 200.000 ₫' }))
  expect(await screen.findByRole('link', { name: /Sản phẩm re/ })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: /Sản phẩm dat/ })).not.toBeInTheDocument()
  expect(calls.some((url) => url.includes('/recommendations/home?limit=8&max_price=200000'))).toBe(true)
})

it('danh sách rỗng trong ngân sách hiện thông báo thay vì món vượt giá', async () => {
  setup(() => list('home', [], { source: 'popular', fallback_reason: 'cold_start' }))
  expect(await screen.findByText('Chưa có sản phẩm trong ngân sách này')).toBeInTheDocument()
})
