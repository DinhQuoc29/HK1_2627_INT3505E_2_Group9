import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { AppRoutes } from '../../App'
import { setAccessToken } from '../../shared/api/client'

const buyer = { id: 'b1', email: 'b@example.com', full_name: 'An', role: 'buyer', created_at: '2026-01-01T00:00:00Z', providers: [], has_password: true, email_verified: true }
const order = (status: string, hasReview = false) => ({
  id: 'o1', checkout_id: 'c1', shop: { id: 's1', name: 'Shop A' }, status, total_amount: 100000,
  shipping: { name: 'An', phone: '0900000000', address: 'HN' },
  items: [{ id: 'item-1', product_id: 'p1', product_name: 'Ấm đun', unit_price: 100000, quantity: 1, line_total: 100000, has_review: hasReview }],
  created_at: '2026-01-01T00:00:00Z', paid_at: '2026-01-01T00:00:00Z', shipped_at: '2026-01-02T00:00:00Z',
  completed_at: status === 'completed' ? '2026-01-03T00:00:00Z' : null, cancelled_at: null, cancelled_by: null,
})

function setup(current: ReturnType<typeof order>, onReview?: (body: unknown) => Response) {
  const posts: unknown[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith('/auth/tokens')) return Response.json({ access_token: 't', token_type: 'Bearer', expires_in: 900, user: buyer })
    if (url === '/api/v1/orders/o1') return Response.json(current)
    if (url === '/api/v1/cart') return Response.json({ groups: [], subtotal_vnd: '0' })
    if (url === '/api/v1/order-items/item-1/review') {
      const body = JSON.parse(String(init?.body))
      posts.push(body)
      return onReview?.(body) ?? Response.json({ id: 'r1' }, { status: 201 })
    }
    return Response.json({}, { status: 404 })
  }))
  render(<MemoryRouter initialEntries={['/orders/o1']}><AppRoutes /></MemoryRouter>)
  return posts
}

afterEach(() => { vi.unstubAllGlobals(); setAccessToken(null) })

it('đơn đã hoàn tất: gửi đánh giá rồi hiện Đã đánh giá', async () => {
  const posts = setup(order('completed'))
  await userEvent.click(await screen.findByRole('button', { name: 'Viết đánh giá' }))
  await userEvent.click(screen.getByRole('button', { name: '4 sao' }))
  await userEvent.type(screen.getByLabelText('Nhận xét (không bắt buộc)'), 'Đun nhanh')
  await userEvent.click(screen.getByRole('button', { name: 'Gửi đánh giá' }))
  expect(await screen.findByText('Đã đánh giá')).toBeInTheDocument()
  expect(posts).toEqual([{ rating: 4, content: 'Đun nhanh' }])
})

it('đơn chưa hoàn tất thì không có nút đánh giá', async () => {
  setup(order('shipping'))
  await screen.findByText('Ấm đun')
  expect(screen.queryByRole('button', { name: 'Viết đánh giá' })).not.toBeInTheDocument()
})

it('hiện lỗi từ server khi gửi đánh giá thất bại', async () => {
  setup(order('completed'), () => new Response(JSON.stringify({ type: '/problems/order-not-completed', title: 'Conflict', status: 409, detail: 'Chỉ đánh giá được khi đơn đã hoàn tất.' }), { status: 409 }))
  await userEvent.click(await screen.findByRole('button', { name: 'Viết đánh giá' }))
  await userEvent.click(screen.getByRole('button', { name: 'Gửi đánh giá' }))
  expect(await screen.findByText('Chỉ đánh giá được khi đơn đã hoàn tất.')).toBeInTheDocument()
})
