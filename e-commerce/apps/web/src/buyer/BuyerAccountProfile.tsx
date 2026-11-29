import { useId, useRef, useState, type ComponentProps, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, type User } from '../shared/api/client'
import { useAuth } from '../shared/auth/AuthContext'
import { AccountSignInMethods } from '../shared/auth/components/AccountSignInMethods'
import { ChangePasswordForm } from '../shared/auth/components/ChangePasswordForm'
import { Alert, Spinner, TextField } from '../shared/auth/components/ui'
import { describeError } from '../shared/auth/errors'
import { roleLabel } from '../shared/auth/roles'
import { AppShell } from '../shared/layout/AppShell'
import { StoreIcon } from '../shared/layout/StoreIcon'
import { BuyerRequestError } from './BuyerFeedback'
import { PersonalizationSettings } from './PersonalizationSettings'
import { buyerErrorMessage, useBuyerRequest } from './useBuyerRequest'

const card = 'min-w-0 rounded-xl bg-white p-4 shadow-xs sm:p-6'
const button = 'inline-flex min-h-9 cursor-pointer items-center justify-center gap-1.5 rounded-lg px-4 py-2 text-sm font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-60'
const primaryButton = `${button} bg-(--store-primary) text-white shadow-xs hover:bg-(--store-primary-hover)`
const secondaryButton = `${button} bg-(--store-soft) hover:bg-(--store-soft-hover)`
const whiteButton = `${button} bg-white shadow-xs hover:text-(--store-primary)`
const joinedDate = new Intl.DateTimeFormat('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric', timeZone: 'Asia/Ho_Chi_Minh' })
const loadLastOrder = () => api.buyerOrders({ limit: 1 })

export default function BuyerAccountProfile({ user }: { user: User }) {
  const [editing, setEditing] = useState(false)
  const [saved, setSaved] = useState(false)
  const editPanelId = useId()
  const editTrigger = useRef<HTMLButtonElement>()
  const joined = <time dateTime={user.created_at}>{joinedDate.format(new Date(user.created_at))}</time>

  function openEditor(trigger: HTMLButtonElement) {
    setSaved(false)
    editTrigger.current = trigger
    setEditing(true)
  }

  function closeEditor() {
    setEditing(false)
    editTrigger.current?.focus()
  }

  function editButton(className: string) {
    return (
      <button type="button" aria-expanded={editing} aria-controls={editPanelId} className={className} onClick={(event) => openEditor(event.currentTarget)}>
        <StoreIcon name="edit" className="size-[18px]" /> Chỉnh sửa hồ sơ
      </button>
    )
  }

  return (
    <AppShell width="max-w-7xl" storefront>
      <div className="flex flex-col gap-8 sm:gap-10">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="mb-1 text-xs font-semibold tracking-wider text-(--store-primary) uppercase">Hồ sơ &amp; Bảo mật</p>
            <h1 className="text-2xl leading-8 font-bold tracking-tight sm:text-[32px] sm:leading-10">Tài khoản của tôi</h1>
          </div>
          <VerificationBadge verified={user.email_verified} full />
        </div>

        <div className="grid items-start gap-6 lg:grid-cols-12">
          <aside aria-label="Tóm tắt tài khoản" className="min-w-0 space-y-6 lg:col-span-4">
            <IdentityCard user={user} joined={joined} action={editButton(`${primaryButton} min-h-11 w-full`)} />
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-(--store-soft) p-4 sm:p-6">
              <div className="min-w-0">
                <h2 className="text-xs font-semibold text-(--store-muted)">Bảo mật tài khoản</h2>
                <p className="mt-1 font-semibold">{user.email_verified ? 'Email đã xác minh' : 'Email chưa xác minh'}</p>
                <p className="mt-1 text-xs text-(--store-muted)">{user.has_password ? 'Đã thiết lập mật khẩu' : 'Chưa thiết lập mật khẩu'}</p>
              </div>
              <span className={`grid size-14 shrink-0 place-items-center rounded-full border-4 ${user.email_verified ? 'border-[#006947] text-[#006947]' : 'border-[#e4beb7] text-(--store-muted)'}`}>
                <StoreIcon name={user.email_verified ? 'shield' : 'mail'} />
              </span>
            </div>
          </aside>

          <div className="min-w-0 space-y-6 lg:col-span-8">
            <section aria-labelledby="personal-details" className={card}>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <CardHeading id="personal-details" icon="person" title="Thông tin cá nhân" description="Cập nhật họ tên hiển thị trên E-Market" />
                {editButton(secondaryButton)}
              </div>
              <dl className="mt-5 grid gap-3 sm:mt-6 sm:grid-cols-2 sm:gap-4">
                <ProfileField label="Họ và tên">{user.full_name}</ProfileField>
                <ProfileField label="Email" badge={<VerificationBadge verified={user.email_verified} />}>{user.email}</ProfileField>
                <ProfileField label="Vai trò">{roleLabel[user.role]}</ProfileField>
                <ProfileField label="Ngày tạo tài khoản">{joined}</ProfileField>
              </dl>
              <div id={editPanelId} hidden={!editing}>
                {editing && <ProfileEditor initial={user.full_name} cancel={closeEditor} done={() => { closeEditor(); setSaved(true) }} />}
              </div>
              {saved && <div className="mt-4"><Alert tone="success">Đã cập nhật họ và tên.</Alert></div>}
            </section>

            <ShippingCard />
            <SignInSettings user={user} />
            <PersonalizationSettings />

            <section aria-labelledby="seller-box" className={`${card} flex flex-wrap items-center justify-between gap-4`}>
              <CardHeading id="seller-box" icon="cart" title="Bán hàng cùng E-Market" description="Mở shop miễn phí với tên shop và nơi bán." />
              <Link to="/seller/register" className={secondaryButton}>Đăng ký bán hàng</Link>
            </section>
          </div>
        </div>
      </div>
    </AppShell>
  )
}

function VerificationBadge({ verified, full = false }: { verified: boolean; full?: boolean }) {
  const status = verified ? 'Đã xác minh' : 'Chưa xác minh'
  return (
    <span className={`inline-flex shrink-0 items-center gap-1.5 rounded-full text-xs font-semibold ${full ? 'px-3 py-1.5' : 'px-2 py-0.5'} ${verified ? 'bg-[#6ffbbe] text-[#005236]' : 'bg-[#ffdad3] text-[#8e1200]'}`}>
      <StoreIcon name={verified ? 'shield' : 'mail'} className={full ? 'size-4' : 'size-3.5'} />
      {full ? `Email ${status.toLocaleLowerCase('vi-VN')}` : status}
    </span>
  )
}

function IdentityCard({ user, joined, action }: { user: User; joined: ReactNode; action: ReactNode }) {
  const initials = user.full_name.trim().split(/\s+/).slice(-2).map((word) => Array.from(word)[0]).join('').toLocaleUpperCase('vi-VN')
  return (
    <section aria-labelledby="profile-name" className={`${card} relative flex flex-col items-center gap-4 overflow-hidden text-center`}>
      <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-0 h-24 bg-linear-to-br from-(--store-primary)/10 via-[#ffdad3]/20 to-transparent" />
      <div className="relative mt-2">
        <span aria-hidden="true" className="grid size-20 place-items-center rounded-full bg-(--store-primary) text-3xl font-bold text-white shadow-md sm:size-24 sm:text-[32px]">{initials || 'EM'}</span>
        {user.email_verified && <span aria-hidden="true" className="absolute right-0 bottom-0 grid size-7 place-items-center rounded-full bg-[#006947] text-white"><StoreIcon name="check" className="size-4" /></span>}
      </div>
      <div className="relative w-full space-y-1">
        <h2 id="profile-name" className="text-xl font-semibold tracking-tight wrap-anywhere">{user.full_name}</h2>
        <p className="text-sm wrap-anywhere text-(--store-muted)">{user.email}</p>
      </div>
      <dl className="grid w-full grid-cols-2 gap-2 pt-2">
        <div className="rounded-lg bg-(--store-soft) p-2">
          <dt className="text-xs text-(--store-muted)">Vai trò</dt>
          <dd className="mt-0.5 text-sm font-semibold">{roleLabel[user.role]}</dd>
        </div>
        <div className="rounded-lg bg-(--store-soft) p-2">
          <dt className="text-xs text-(--store-muted)">Ngày tạo</dt>
          <dd className="mt-0.5 text-sm font-semibold tabular-nums">{joined}</dd>
        </div>
      </dl>
      {action}
    </section>
  )
}

function CardHeading({ id, icon, title, description }: { id: string; icon: ComponentProps<typeof StoreIcon>['name']; title: string; description?: string }) {
  return (
    <div className="flex min-w-0 items-center gap-2.5">
      <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-[#ffdad3] text-[#8e1200]"><StoreIcon name={icon} className="size-5" /></span>
      <div className="min-w-0">
        <h2 id={id} className="text-xl font-semibold tracking-tight">{title}</h2>
        {description && <p className="text-xs text-(--store-muted)">{description}</p>}
      </div>
    </div>
  )
}

function ProfileField({ label, badge, children }: { label: string; badge?: ReactNode; children: ReactNode }) {
  return (
    <div className="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1.5 rounded-lg bg-(--store-soft) p-4">
      <dt className="text-xs text-(--store-muted)">{label}</dt>
      {badge && <dd>{badge}</dd>}
      <dd className="col-span-2 font-semibold wrap-anywhere">{children}</dd>
    </div>
  )
}

function ProfileEditor({ initial, cancel, done }: { initial: string; cancel: () => void; done: () => void }) {
  const { updateProfile } = useAuth()
  const [saving, setSaving] = useState(false)
  const [fieldError, setFieldError] = useState('')
  const [requestError, setRequestError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving) return
    const name = String(new FormData(event.currentTarget).get('full_name') ?? '').trim()
    setFieldError('')
    setRequestError('')
    if (!name) {
      setFieldError('Vui lòng nhập họ và tên.')
      return
    }
    if (name === initial) {
      cancel()
      return
    }
    setSaving(true)
    try {
      await updateProfile(name)
      done()
    } catch (error) {
      const problem = describeError(error)
      const field = problem.fields.find(({ field }) => field === 'full_name')
      if (field) setFieldError(field.message)
      else setRequestError(problem.message ?? 'Không lưu được hồ sơ. Vui lòng thử lại.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={submit} aria-busy={saving} className="mt-4 space-y-3 rounded-xl bg-(--store-soft-hover) p-4">
      <TextField label="Họ và tên mới" name="full_name" autoComplete="name" defaultValue={initial} maxLength={100} autoFocus disabled={saving} error={fieldError || undefined} />
      {requestError && <Alert>{requestError}</Alert>}
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" className={whiteButton} disabled={saving} onClick={cancel}>Hủy</button>
        <button type="submit" className={primaryButton} disabled={saving}>{saving ? 'Đang lưu…' : 'Lưu thay đổi'}</button>
      </div>
    </form>
  )
}

function ShippingCard() {
  const { state, retry } = useBuyerRequest(loadLastOrder)
  const order = state.status === 'ready' ? state.data.items[0] : undefined
  return (
    <section aria-labelledby="shipping-title" className={card}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <CardHeading id="shipping-title" icon="pin" title="Địa chỉ giao hàng" description="Địa chỉ nhận hàng từ đơn mua gần nhất" />
        <Link to="/orders" className={primaryButton}>Xem đơn mua <StoreIcon name="arrow" className="size-4" /></Link>
      </div>
      <div className="mt-5 rounded-xl bg-(--store-soft) p-4 sm:mt-6">
        {state.status === 'loading' && <Spinner label="Đang tải địa chỉ giao hàng…" />}
        {state.status === 'error' && <BuyerRequestError message={buyerErrorMessage(state.error, 'Không tải được địa chỉ từ đơn mua.')} retry={retry} />}
        {state.status === 'ready' && !order && <p className="text-sm text-(--store-muted)">Bạn chưa có đơn mua.</p>}
        {order && (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0 space-y-1.5">
              <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                <p className="font-semibold wrap-anywhere">{order.shipping.name}</p>
                <p className="text-sm wrap-anywhere text-(--store-muted)">{order.shipping.phone}</p>
              </div>
              <p className="text-sm wrap-anywhere text-(--store-muted)">{order.shipping.address}</p>
            </div>
            <Link to={`/orders/${order.id}`} className={whiteButton}>Xem chi tiết đơn</Link>
          </div>
        )}
      </div>
    </section>
  )
}

function SignInSettings({ user }: { user: User }) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  return (
    <AccountSignInMethods
      storefront
      passwordSettings={{
        action: (
          <button type="button" aria-expanded={open} aria-controls={panelId} className={whiteButton} onClick={() => setOpen((value) => !value)}>
            {open ? 'Đóng biểu mẫu' : user.has_password ? 'Đổi mật khẩu' : 'Đặt mật khẩu'}
          </button>
        ),
        details: <div id={panelId} hidden={!open} className="pb-4">{open && <ChangePasswordForm embedded storefront />}</div>,
      }}
    />
  )
}
