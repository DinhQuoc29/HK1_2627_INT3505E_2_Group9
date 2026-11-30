import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { AppRoutes } from '../../../App'
import { setAccessToken } from '../../../shared/api/client'

const buyerUser = {
  id: 'u1',
  email: 'buyer@example.com',
  full_name: 'Minh Anh',
  role: 'buyer' as const,
  created_at: '2026-01-01T00:00:00Z',
  providers: [] as string[],
  has_password: true,
  email_verified: true,
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const problem = (status: number, slug: string, detail: string) =>
  new Response(
    JSON.stringify({ type: `/problems/${slug}`, title: 'Error', status, detail }),
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  )

type Call = { method: string; path: string; body?: unknown }

function mountStudio(route: (c: Call) => Response | undefined) {
  const calls: Call[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const path = String(url).replace('/api/v1', '')
      const method = init?.method ?? 'GET'
      const body = init?.body ? JSON.parse(String(init.body)) : undefined
      const call = { method, path, body }
      calls.push(call)
      if (path === '/auth/tokens') {
        return json({ access_token: 'tok', token_type: 'Bearer', expires_in: 900, user: buyerUser })
      }
      if (path === '/tryon/mannequins') {
        return json({
          items: [
            { id: 'female_party_01', name: 'Nữ — Dự tiệc / Thanh lịch', gender: 'female', style: 'party', preview_url: '' },
            { id: 'female_office_01', name: 'Nữ — Công sở / Dạo phố', gender: 'female', style: 'office', preview_url: '' },
          ],
        })
      }
      if (path.startsWith('/tryon/cutouts')) return json({ items: [] })
      if (path === '/tryon/quota') {
        return json({ daily_limit: 5, used_today: 1, remaining: 4, resets_at: '2026-11-27T00:00:00Z' })
      }
      return route(call) ?? json({}, 404)
    }),
  )
  render(
    <MemoryRouter initialEntries={['/outfit-studio']}>
      <AppRoutes />
    </MemoryRouter>,
  )
  return calls
}

afterEach(() => {
  vi.unstubAllGlobals()
  setAccessToken(null)
})

describe('Phòng phối đồ 2D (Ma-nơ-canh) & nút Mặc thử AI', () => {
  it('mặc định hiển thị Bảng phối Lookbook PNG; chuyển sang Ma-nơ-canh 2D và đổi món cập nhật ngân sách 0 request AI', async () => {
    const calls = mountStudio(() => undefined)
    expect(await screen.findByRole('heading', { name: 'Phòng phối đồ 2D & mặc thử AI' })).toBeInTheDocument()
    expect(screen.getByTestId('lookbook-stage')).toBeInTheDocument()

    // Đổi sang 2 sản phẩm Tiki khác -> cập nhật tức thì trên Lookbook, 0 request AI
    await userEvent.click(screen.getByRole('button', { name: /Đầm xòe công sở dự tiệc rút eo Hàn Quốc/ }))
    await userEvent.click(screen.getByRole('button', { name: /Túi vải Canvas UAG tối giản/ }))
    expect(screen.getByText(/Đã đổi thử 2 lần trên 2D \(0₫\)/)).toBeInTheDocument()

    // Tích "Đã có sẵn (0₫)" ở slot Váy dự tiệc -> chỉ còn tiền giày (268.000₫) + túi (200.000₫) = 468.000₫
    const ownedCheckboxes = screen.getAllByRole('checkbox', { name: /Đã có sẵn/ })
    await userEvent.click(ownedCheckboxes[0])
    expect(screen.getByText(/468\.000₫/)).toBeInTheDocument()

    // Chuyển sang Ma-nơ-canh 2D -> hiện ma-nơ-canh nữ với trang phục căn theo tâm vai/cổ
    await userEvent.click(screen.getByRole('tab', { name: 'Ma-nơ-canh 2D' }))
    expect(screen.getByTestId('mannequin-stage')).toBeInTheDocument()
    expect(screen.getByAltText('Ma-nơ-canh nữ chuẩn tỷ lệ')).toBeInTheDocument()

    expect(calls.filter((c) => c.path === '/tryon/jobs')).toHaveLength(0)
  })

  it('bấm Mặc thử lên người mẫu trúng cache R2 trả ảnh ngay và giữ ảnh khi chỉ đổi túi xách', async () => {
    const calls = mountStudio((c) => {
      if (c.method === 'POST' && c.path === '/tryon/jobs') {
        return json({
          id: 'job-1',
          status: 'completed',
          cache_hit: true,
          fallback_to_2d: false,
          bundle_hash: 'a'.repeat(64),
          mannequin_id: 'female_party_01',
          result_url: 'https://cdn.example.local/tryon/cached.webp',
          wearable_items: [],
          accessory_items: [],
          error_code: null,
          error_detail: null,
          quota: { daily_limit: 5, used_today: 1, remaining: 4, resets_at: '2026-11-27T00:00:00Z' },
          created_at: '2026-11-26T10:00:00Z',
          completed_at: '2026-11-26T10:00:01Z',
        })
      }
      return undefined
    })

    await screen.findByRole('heading', { name: 'Phòng phối đồ 2D & mặc thử AI' })
    await userEvent.click(screen.getByRole('button', { name: 'Mặc thử lên người mẫu' }))

    expect(await screen.findByAltText('Ảnh mặc thử AI trên người mẫu')).toHaveAttribute(
      'src',
      'https://cdn.example.local/tryon/cached.webp',
    )
    expect(screen.getByText(/Dùng ảnh đã lưu sẵn cho bộ đồ này — không trừ lượt dùng hôm nay/)).toBeInTheDocument()
    expect(calls.filter((c) => c.path === '/tryon/jobs')).toHaveLength(1)

    // Đổi túi xách (phụ kiện) -> KHÔNG quay về 2D, KHÔNG gọi lại AI, ảnh người mẫu vẫn giữ nguyên!
    await userEvent.click(screen.getByRole('button', { name: /Túi xách da Yuumy Seasand YTX28/ }))
    expect(screen.getByAltText('Ảnh mặc thử AI trên người mẫu')).toBeInTheDocument()
    expect(calls.filter((c) => c.path === '/tryon/jobs')).toHaveLength(1)
  })

  it('xử lý hết quota 429 mà không phá trải nghiệm đổi đồ trên ma-nơ-canh 2D', async () => {
    mountStudio((c) => {
      if (c.method === 'POST' && c.path === '/tryon/jobs') {
        return problem(429, 'tryon-quota-exceeded', 'Bạn đã dùng hết 5 lượt mặc thử AI trong hôm nay.')
      }
      return undefined
    })

    await screen.findByRole('heading', { name: 'Phòng phối đồ 2D & mặc thử AI' })
    await userEvent.click(screen.getByRole('button', { name: 'Mặc thử lên người mẫu' }))

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Bạn đã dùng hết 5 lượt mặc thử AI trong hôm nay.')
    })
    expect(screen.getByRole('button', { name: 'Đã hết lượt AI hôm nay' })).toBeDisabled()
  })
})
