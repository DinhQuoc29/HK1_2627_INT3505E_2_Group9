import { setAccessToken } from '../../api/client'
import { enableTracking, flush, sessionId, track } from '../tracker'

type Sent = { url: string; headers: Record<string, string>; body: { events: { event_type: string; client_event_id: string }[] }; keepalive?: boolean }

function captureFetch() {
  const sent: Sent[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    sent.push({ url, headers: init.headers as Record<string, string>, body: JSON.parse(String(init.body)), keepalive: init.keepalive })
    return new Response(JSON.stringify({ received: 1, stored: 1 }), { status: 202 })
  }))
  return sent
}

beforeEach(() => { localStorage.clear(); enableTracking(true); vi.useFakeTimers() })
afterEach(() => { flush(); enableTracking(false); vi.useRealTimers(); vi.unstubAllGlobals(); setAccessToken(null) })

it('gom sự kiện theo lô, gửi kèm X-Session-Id cố định và keepalive', async () => {
  const sent = captureFetch()
  track({ event_type: 'product_view', product_id: 'p1', dwell_ms: 1000 })
  track({ event_type: 'search', search_query: 'tai nghe' })
  expect(sent).toHaveLength(0)
  await vi.advanceTimersByTimeAsync(4000)
  expect(sent).toHaveLength(1)
  const [batch] = sent
  expect(batch.url).toBe('/api/v1/events')
  expect(batch.keepalive).toBe(true)
  expect(batch.headers['X-Session-Id']).toBe(sessionId())
  expect(batch.body.events.map((e) => e.event_type)).toEqual(['product_view', 'search'])
  expect(new Set(batch.body.events.map((e) => e.client_event_id)).size).toBe(2)
  expect(sessionId()).toBe(localStorage.getItem('e-market:session-id'))
})

it('gửi ngay khi đủ 20 sự kiện và gắn token nếu đã đăng nhập', async () => {
  const sent = captureFetch()
  setAccessToken('tok')
  for (let i = 0; i < 20; i += 1) track({ event_type: 'impression', product_id: `p${i}`, position: i })
  await vi.waitFor(() => expect(sent).toHaveLength(1))
  expect(sent[0].body.events).toHaveLength(20)
  expect(sent[0].headers.Authorization).toBe('Bearer tok')
})

it('lỗi mạng khi gửi sự kiện không làm hỏng trang', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('offline') }))
  track({ event_type: 'click', product_id: 'p1' })
  await expect(vi.advanceTimersByTimeAsync(4000)).resolves.not.toThrow()
})
