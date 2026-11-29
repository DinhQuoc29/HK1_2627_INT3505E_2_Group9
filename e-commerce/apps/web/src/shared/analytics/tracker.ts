/**
 * Thu thập sự kiện hành vi cho gợi ý (POST /api/v1/events).
 *
 * - Gom theo lô (tối đa 20 sự kiện hoặc 4 giây), gửi bằng fetch keepalive khi rời trang.
 * - `X-Session-Id` là UUID lưu trong localStorage, gắn các sự kiện của cùng một trình duyệt.
 * - Server tự bỏ qua sự kiện của người đã tắt cá nhân hóa; client không cần biết trạng thái đó.
 * - Lỗi gửi không ảnh hưởng trải nghiệm mua sắm (nuốt lỗi, không thử lại vô hạn).
 * - Tắt trong môi trường test (trừ khi gọi enableTracking) để không làm nhiễu các mock fetch.
 */
import { api, type ClientEvent } from '../api/client'

const SESSION_KEY = 'e-market:session-id'
const MAX_BATCH = 20
const FLUSH_MS = 4000

let queue: ClientEvent[] = []
let timer: ReturnType<typeof setTimeout> | undefined
let enabled = import.meta.env.MODE !== 'test'
let memorySession: string | undefined

export function enableTracking(value: boolean) { enabled = value }

export function uuid(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID()
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16)
  })
}

export function sessionId(): string {
  try {
    let id = localStorage.getItem(SESSION_KEY)
    if (!id) { id = uuid(); localStorage.setItem(SESSION_KEY, id) }
    return id
  } catch {
    memorySession ??= uuid()
    return memorySession
  }
}

export function flush(): void {
  if (timer) { clearTimeout(timer); timer = undefined }
  if (!queue.length) return
  const batch = queue.splice(0, 50)
  void api.sendEvents(batch, sessionId()).catch(() => undefined)
  if (queue.length) flush()
}

export function track(event: Omit<ClientEvent, 'client_event_id' | 'occurred_at'>): void {
  if (!enabled) return
  queue.push({ ...event, client_event_id: uuid(), occurred_at: new Date().toISOString() })
  if (queue.length >= MAX_BATCH) flush()
  else timer ??= setTimeout(flush, FLUSH_MS)
}

if (typeof window !== 'undefined') {
  window.addEventListener('pagehide', flush)
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') flush() })
}
