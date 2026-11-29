import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { AppRoutes } from '../../App'
import { setAccessToken } from '../../shared/api/client'

const admin = { id: 'a1', email: 'admin@example.com', full_name: 'Admin', role: 'admin', created_at: '2026-01-01T00:00:00Z', providers: [], has_password: true, email_verified: true }
const cat = (id: string, name: string, parent: string | null, products = 0, children = 0) =>
  ({ id, name, slug: id, level: parent ? 2 : 1, parent_id: parent, product_count: products, child_count: children, updated_at: '2026-01-01T00:00:00Z' })

function setup(categories: ReturnType<typeof cat>[], onWrite?: (url: string, method: string, body: unknown) => Response | undefined) {
  const writes: { url: string; method: string; body: unknown }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    if (url.endsWith('/auth/tokens')) return Response.json({ access_token: 't', token_type: 'Bearer', expires_in: 900, user: admin })
    if (url === '/api/v1/admin/categories' && method === 'GET') return Response.json(categories)
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    writes.push({ url, method, body })
    return onWrite?.(url, method, body) ?? Response.json(cat('new', 'x', null), { status: 201 })
  }))
  render(<MemoryRouter initialEntries={['/admin/categories']}><AppRoutes /></MemoryRouter>)
  return writes
}

afterEach(() => { vi.unstubAllGlobals(); setAccessToken(null) })

const tree = [cat('dien-tu', 'Điện tử', null, 0, 1), cat('sach', 'Sách', null, 0, 0), cat('tai-nghe', 'Tai nghe', 'dien-tu', 3)]

it('hiển thị cây và tạo danh mục con', async () => {
  const writes = setup(tree)
  expect(await screen.findByText('Tai nghe')).toBeInTheDocument()
  await userEvent.type(screen.getByLabelText('Tên danh mục mới'), 'Loa')
  await userEvent.selectOptions(screen.getByLabelText('Thuộc danh mục'), 'dien-tu')
  await userEvent.click(screen.getByRole('button', { name: 'Thêm danh mục' }))
  expect(await screen.findByText('Đã tạo danh mục “Loa”.')).toBeInTheDocument()
  expect(writes[0]).toEqual({ url: '/api/v1/admin/categories', method: 'POST', body: { name: 'Loa', parent_id: 'dien-tu' } })
})

it('chuyển danh mục con sang cha khác và chặn xóa danh mục còn sản phẩm', async () => {
  const writes = setup(tree)
  await screen.findByText('Tai nghe')
  const [electronics, headphones, books] = screen.getAllByRole('button', { name: 'Xóa' })
  expect(electronics).toBeDisabled()   // còn danh mục con
  expect(headphones).toBeDisabled()    // còn sản phẩm
  expect(books).toBeEnabled()
  await userEvent.selectOptions(screen.getByLabelText('Chuyển Tai nghe sang danh mục'), 'sach')
  expect(writes[0]).toEqual({ url: '/api/v1/admin/categories/tai-nghe', method: 'PATCH', body: { parent_id: 'sach' } })
})

it('hiện lỗi nghiệp vụ từ server', async () => {
  setup(tree, () => new Response(JSON.stringify({ type: '/problems/category-name-taken', title: 'Conflict', status: 409, detail: 'Đã có danh mục cùng tên trong cùng danh mục cha.' }), { status: 409 }))
  await userEvent.type(await screen.findByLabelText('Tên danh mục mới'), 'Sách')
  await userEvent.click(screen.getByRole('button', { name: 'Thêm danh mục' }))
  expect(await screen.findByText('Đã có danh mục cùng tên trong cùng danh mục cha.')).toBeInTheDocument()
})
