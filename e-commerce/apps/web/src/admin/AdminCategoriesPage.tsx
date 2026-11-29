import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { api, type AdminCategory } from '../shared/api/client'
import { Alert, Spinner } from '../shared/auth/components/ui'
import { describeError } from '../shared/auth/errors'
import { AppShell } from '../shared/layout/AppShell'

const btn = 'rounded-lg border border-zinc-300 px-2.5 py-1.5 text-xs font-medium transition hover:bg-zinc-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-zinc-700 dark:hover:bg-zinc-800'
const input = 'h-9 rounded-lg border border-zinc-300 bg-white px-3 text-sm dark:border-zinc-700 dark:bg-zinc-900'

/** Admin quản lý cây danh mục 2 cấp (REQ-04): tạo, đổi tên, chuyển danh mục con sang cha khác, xóa danh mục trống. */
export default function AdminCategoriesPage() {
  const [items, setItems] = useState<AdminCategory[]>()
  const [message, setMessage] = useState<{ tone: 'error' | 'success'; text: string }>()
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setItems(await api.adminCategories())
    } catch (e) {
      setItems([])
      setMessage({ tone: 'error', text: describeError(e).message ?? 'Không tải được danh mục.' })
    }
  }, [])
  useEffect(() => { void load() }, [load])

  const roots = useMemo(() => (items ?? []).filter((c) => c.level === 1), [items])
  const childrenOf = (id: string) => (items ?? []).filter((c) => c.parent_id === id)

  async function run(action: () => Promise<unknown>, ok: string) {
    setBusy(true)
    setMessage(undefined)
    try {
      await action()
      setMessage({ tone: 'success', text: ok })
      await load()
    } catch (e) {
      setMessage({ tone: 'error', text: describeError(e).message ?? 'Thao tác không thành công.' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <AppShell>
      <div className="space-y-6">
        <header>
          <h1 className="text-2xl font-semibold">Danh mục sản phẩm</h1>
          <p className="mt-1 text-sm text-zinc-500">Cây 2 cấp: người bán chọn danh mục cấp 2, người mua duyệt theo cả hai cấp. Đổi tên hoặc chuyển danh mục không làm sản phẩm mất danh mục.</p>
        </header>
        {message && <Alert tone={message.tone}>{message.text}</Alert>}
        <CreateForm roots={roots} busy={busy} onCreate={(body) => run(() => api.adminCreateCategory(body), `Đã tạo danh mục “${body.name}”.`)} />
        {items === undefined ? <Spinner label="Đang tải danh mục…" /> : (
          <ul className="space-y-4">
            {roots.map((root) => (
              <li key={root.id} className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
                <CategoryRow category={root} roots={roots} busy={busy} run={run} />
                <ul className="mt-3 space-y-2 border-l border-zinc-200 pl-4 dark:border-zinc-800">
                  {childrenOf(root.id).map((child) => (
                    <li key={child.id}><CategoryRow category={child} roots={roots} busy={busy} run={run} /></li>
                  ))}
                  {!childrenOf(root.id).length && <li className="text-xs text-zinc-500">Chưa có danh mục con.</li>}
                </ul>
              </li>
            ))}
          </ul>
        )}
      </div>
    </AppShell>
  )
}

function CreateForm({ roots, busy, onCreate }: {
  roots: AdminCategory[]; busy: boolean; onCreate: (body: { name: string; parent_id: string | null }) => Promise<void>
}) {
  const [name, setName] = useState('')
  const [parent, setParent] = useState('')
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (name.trim().length < 2) return
    await onCreate({ name: name.trim(), parent_id: parent || null })
    setName('')
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-2 rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
      <label className="flex flex-col gap-1 text-xs font-medium">Tên danh mục mới
        <input className={input} value={name} onChange={(e) => setName(e.target.value)} minLength={2} maxLength={100} required />
      </label>
      <label className="flex flex-col gap-1 text-xs font-medium">Thuộc danh mục
        <select className={input} value={parent} onChange={(e) => setParent(e.target.value)}>
          <option value="">(Cấp 1 — không có cha)</option>
          {roots.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
        </select>
      </label>
      <button type="submit" disabled={busy} className={`${btn} h-9`}>Thêm danh mục</button>
    </form>
  )
}

function CategoryRow({ category, roots, busy, run }: {
  category: AdminCategory; roots: AdminCategory[]; busy: boolean
  run: (action: () => Promise<unknown>, ok: string) => Promise<void>
}) {
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(category.name)
  const canDelete = category.product_count === 0 && category.child_count === 0

  return (
    <div className="flex flex-wrap items-center gap-2">
      {editing ? (
        <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => {
          e.preventDefault()
          void run(() => api.adminUpdateCategory(category.id, { name: name.trim() }), 'Đã đổi tên danh mục.').then(() => setEditing(false))
        }}>
          <input aria-label={`Tên mới cho ${category.name}`} className={input} value={name} onChange={(e) => setName(e.target.value)} minLength={2} maxLength={100} />
          <button type="submit" disabled={busy} className={btn}>Lưu</button>
          <button type="button" className={btn} onClick={() => { setEditing(false); setName(category.name) }}>Hủy</button>
        </form>
      ) : (
        <>
          <span className={category.level === 1 ? 'font-semibold' : 'text-sm'}>{category.name}</span>
          <span className="text-xs text-zinc-500">/{category.slug} · {category.product_count} sản phẩm</span>
          <button type="button" className={btn} onClick={() => setEditing(true)}>Đổi tên</button>
        </>
      )}
      {category.level === 2 && (
        <select aria-label={`Chuyển ${category.name} sang danh mục`} className={`${input} h-8 text-xs`} value={category.parent_id ?? ''} disabled={busy}
          onChange={(e) => void run(() => api.adminUpdateCategory(category.id, { parent_id: e.target.value }), 'Đã chuyển danh mục.')}>
          {roots.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
        </select>
      )}
      <button type="button" disabled={busy || !canDelete} title={canDelete ? undefined : 'Chỉ xóa được danh mục không còn sản phẩm và danh mục con'}
        className={`${btn} text-red-700`} onClick={() => void run(() => api.adminDeleteCategory(category.id), `Đã xóa “${category.name}”.`)}>
        Xóa
      </button>
    </div>
  )
}
