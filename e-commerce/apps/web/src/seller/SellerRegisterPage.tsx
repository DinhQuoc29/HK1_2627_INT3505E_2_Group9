import { zodResolver } from '@hookform/resolvers/zod'
import { forwardRef, useCallback, useEffect, useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, Navigate } from 'react-router-dom'
import { ApiError, api, type Province, type SellerApplication } from '../shared/api/client'
import { useAuth } from '../shared/auth/AuthContext'
import { Spinner } from '../shared/auth/components/ui'
import { describeError } from '../shared/auth/errors'
import { shopSchema, type ShopValues } from '../shared/auth/schemas'
import { StoreIcon } from '../shared/layout/StoreIcon'
import { AppShell } from '../shared/layout/AppShell'

const dateFormat = new Intl.DateTimeFormat('vi-VN', { dateStyle: 'long', timeZone: 'Asia/Ho_Chi_Minh' })
const panel = 'min-w-0 rounded-2xl bg-white p-5 shadow-sm sm:p-7'
const fieldControl = 'h-12 w-full rounded-xl border border-[#d9e3f6] bg-[#eff4ff] px-4 text-sm text-[#121c2a] placeholder:text-[#5b403b]/70 transition focus:border-[#b32007] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#b32007]/15 disabled:cursor-not-allowed disabled:opacity-60'

/** Đăng ký người bán: nộp hồ sơ (cần email đã xác minh) rồi chờ admin duyệt. */
export default function SellerRegisterPage() {
  const { user, refreshUser } = useAuth()
  const [provinces, setProvinces] = useState<Province[] | null>(null)
  const [application, setApplication] = useState<SellerApplication | null | undefined>(undefined)
  const [formError, setFormError] = useState<string>()
  const [checking, setChecking] = useState(false)

  const loadApplication = useCallback(async () => {
    setChecking(true)
    setFormError(undefined)
    try {
      const latest = await api.myApplication()
      setApplication(latest)
      if (latest.status === 'approved') await refreshUser().catch(() => undefined)
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) setApplication(null)
      else {
        setApplication((current) => current ?? null)
        setFormError(describeError(error).message ?? 'Không kiểm tra được trạng thái hồ sơ.')
      }
    } finally {
      setChecking(false)
    }
  }, [refreshUser])

  useEffect(() => {
    if (user?.role !== 'buyer') return
    let cancelled = false
    api.provinces().then(
      (items) => { if (!cancelled) setProvinces(items) },
      () => { if (!cancelled) { setProvinces([]); setFormError('Không tải được danh sách tỉnh/thành. Vui lòng tải lại trang.') } },
    )
    void loadApplication()
    return () => { cancelled = true }
  }, [loadApplication, user?.role])

  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm<ShopValues>({
    resolver: zodResolver(shopSchema),
    defaultValues: { name: '', province_code: '' },
  })

  if (user?.role === 'seller') return <Navigate to="/seller" replace />
  if (user?.role === 'admin') return <Navigate to="/admin" replace />

  const onSubmit = handleSubmit(async (values) => {
    setFormError(undefined)
    try {
      setApplication(await api.applySeller(values))
    } catch (error) {
      const details = describeError(error)
      details.fields.forEach((field) => {
        if (field.field === 'name' || field.field === 'province_code') {
          setError(field.field, { message: field.message })
        }
      })
      setFormError(details.message)
    }
  })

  const needsVerification = !user?.email_verified

  return (
    <AppShell width="max-w-5xl" storefront>
      <div className="space-y-6">
        <header>
          <Link to="/account" className="mb-4 inline-flex min-h-9 items-center gap-2 rounded-sm text-sm font-medium text-[#5b403b] transition hover:text-[#b32007]">
            <StoreIcon name="arrow" className="size-4 rotate-180" />
            Tài khoản
          </Link>
          <p className="mb-2 text-xs font-semibold uppercase tracking-[0.12em] text-[#b32007]">Dành cho người bán</p>
          <h1 className="text-3xl font-bold tracking-tight text-[#121c2a] sm:text-[2rem]">Mở shop trên E-Market</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-[#5b403b]">
            Gửi thông tin cửa hàng để quản trị viên xem xét. Bạn sẽ nhận email khi hồ sơ được xử lý.
          </p>
        </header>

        <div className="grid min-w-0 items-start gap-5 lg:grid-cols-[minmax(0,1.35fr)_minmax(17rem,0.8fr)]">
          <section className={panel} aria-labelledby="shop-application-title">
            <div className="mb-6 flex items-start gap-3">
              <div className="grid size-11 shrink-0 place-items-center rounded-xl bg-[#ffdad3] text-[#b32007]">
                <StoreIcon name="store" className="size-5" />
              </div>
              <div>
                <h2 id="shop-application-title" className="text-lg font-semibold text-[#121c2a]">Hồ sơ cửa hàng</h2>
                <p className="mt-1 text-sm leading-5 text-[#5b403b]">Tên shop và tỉnh/thành nơi bạn kinh doanh.</p>
              </div>
            </div>

            {formError && <ShopNotice tone="error">{formError}</ShopNotice>}

            {application === undefined || provinces === null ? (
              <div className="flex min-h-32 items-center justify-center">
                <Spinner label="Đang tải thông tin hồ sơ…" />
              </div>
            ) : application?.status === 'pending' ? (
              <PendingApplication application={application} checking={checking} onCheck={loadApplication} />
            ) : application?.status === 'approved' ? (
              <div className="space-y-4">
                <ShopNotice tone="success">Hồ sơ đã được duyệt. Đang mở khu vực người bán…</ShopNotice>
                <button type="button" className={secondaryAction} disabled={checking} onClick={() => void loadApplication()}>
                  {checking ? 'Đang kiểm tra…' : 'Kiểm tra trạng thái'}
                </button>
              </div>
            ) : (
              <div className="space-y-5">
                {application?.status === 'rejected' && (
                  <ShopNotice tone="warning">
                    <span className="font-semibold">Hồ sơ “{application.shop_name}” chưa được duyệt.</span>
                    <span className="mt-1 block">Lý do: {application.reject_reason || 'Chưa có lý do được cung cấp.'} Bạn có thể chỉnh sửa thông tin và gửi lại.</span>
                  </ShopNotice>
                )}
                {needsVerification && (
                  <ShopNotice tone="info">
                    Xác minh email trước khi gửi hồ sơ. Có thể gửi lại email xác minh từ thanh thông báo phía trên.
                  </ShopNotice>
                )}

                <form onSubmit={onSubmit} noValidate className="space-y-5">
                  <ShopField
                    id="shop-name"
                    label="Tên shop"
                    error={errors.name?.message}
                    placeholder="Ví dụ: Tiệm Nhà An"
                    autoComplete="organization"
                    maxLength={150}
                    disabled={isSubmitting}
                    {...register('name')}
                  />
                  <div>
                    <label htmlFor="shop-province" className="mb-2 block text-sm font-semibold text-[#121c2a]">
                      Tỉnh / thành phố nơi bán
                    </label>
                    <select
                      id="shop-province"
                      aria-invalid={!!errors.province_code}
                      aria-describedby={errors.province_code ? 'shop-province-error' : undefined}
                      disabled={!provinces.length || isSubmitting}
                      className={fieldControl + (errors.province_code ? ' border-[#ba1a1a] ring-2 ring-[#ba1a1a]/15' : '')}
                      {...register('province_code')}
                    >
                      <option value="">Chọn tỉnh/thành phố</option>
                      {provinces.map((province) => (
                        <option key={province.code} value={province.code}>{province.name}</option>
                      ))}
                    </select>
                    {errors.province_code?.message && (
                      <p id="shop-province-error" className="mt-1.5 text-xs text-[#ba1a1a]">{errors.province_code.message}</p>
                    )}
                  </div>

                  <button type="submit" disabled={needsVerification || isSubmitting || !provinces.length} className={primaryAction}>
                    {isSubmitting && <span aria-hidden="true" className="size-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />}
                    {isSubmitting ? 'Đang gửi hồ sơ…' : 'Gửi hồ sơ mở shop'}
                    {!isSubmitting && <StoreIcon name="arrow" className="size-4" />}
                  </button>
                </form>
              </div>
            )}
          </section>

          <aside className={panel} aria-labelledby="application-steps-title">
            <div className="mb-5 flex items-center gap-3">
              <div className="grid size-10 shrink-0 place-items-center rounded-xl bg-[#eff4ff] text-[#b32007]">
                <StoreIcon name="check" className="size-5" />
              </div>
              <h2 id="application-steps-title" className="text-lg font-semibold text-[#121c2a]">Các bước mở shop</h2>
            </div>
            <ol className="space-y-5">
              <ApplicationStep number="01" title="Điền thông tin" description="Nhập tên shop và tỉnh/thành nơi kinh doanh." />
              <ApplicationStep number="02" title="Xác minh email" description="Tài khoản cần xác minh email trước khi gửi hồ sơ." />
              <ApplicationStep number="03" title="Chờ xét duyệt" description="Quản trị viên xem xét hồ sơ và gửi kết quả qua email." />
            </ol>
            <div className="mt-6 flex items-start gap-3 rounded-xl bg-[#eff4ff] p-4 text-sm leading-5 text-[#5b403b]">
              <StoreIcon name="shield" className="mt-0.5 size-4 shrink-0 text-[#006947]" />
              <p>Hồ sơ đã gửi vẫn được lưu để bạn kiểm tra trạng thái sau.</p>
            </div>
          </aside>
        </div>
      </div>
    </AppShell>
  )
}

function PendingApplication({ application, checking, onCheck }: {
  application: SellerApplication
  checking: boolean
  onCheck: () => Promise<void>
}) {
  return (
    <div className="space-y-5">
      <ShopNotice tone="warning">
        <span className="font-semibold">Hồ sơ đang chờ duyệt</span>
        <span className="mt-1 block">Bạn sẽ nhận email khi hồ sơ được xử lý.</span>
      </ShopNotice>
      <dl className="divide-y divide-[#e6eeff] rounded-xl bg-[#f8f9ff] px-4">
        <div className="py-3">
          <dt className="text-xs text-[#5b403b]">Tên shop</dt>
          <dd className="mt-1 font-semibold text-[#121c2a]">{application.shop_name}</dd>
        </div>
        <div className="py-3">
          <dt className="text-xs text-[#5b403b]">Tỉnh / thành phố</dt>
          <dd className="mt-1 font-medium text-[#121c2a]">{application.province_name}</dd>
        </div>
        <div className="py-3">
          <dt className="text-xs text-[#5b403b]">Ngày gửi hồ sơ</dt>
          <dd className="mt-1 font-medium text-[#121c2a]">{dateFormat.format(new Date(application.created_at))}</dd>
        </div>
      </dl>
      <button type="button" className={secondaryAction} disabled={checking} onClick={() => void onCheck()}>
        <StoreIcon name="check" className="size-4" />
        {checking ? 'Đang kiểm tra…' : 'Kiểm tra trạng thái hồ sơ'}
      </button>
    </div>
  )
}

function ApplicationStep({ number, title, description }: { number: string; title: string; description: string }) {
  return (
    <li className="flex gap-3">
      <span className="grid size-8 shrink-0 place-items-center rounded-full bg-[#fff2ef] text-xs font-bold text-[#b32007]">{number}</span>
      <div className="min-w-0">
        <h3 className="text-sm font-semibold text-[#121c2a]">{title}</h3>
        <p className="mt-1 text-sm leading-5 text-[#5b403b]">{description}</p>
      </div>
    </li>
  )
}

// forwardRef: react-hook-form cần ref của <input> để đọc giá trị (thiếu ref thì giá trị luôn là undefined).
const ShopField = forwardRef<HTMLInputElement, {
  id: string
  label: string
  error?: string
} & React.InputHTMLAttributes<HTMLInputElement>>(function ShopField({ id, label, error, ...inputProps }, ref) {
  return (
    <div>
      <label htmlFor={id} className="mb-2 block text-sm font-semibold text-[#121c2a]">{label}</label>
      <input
        ref={ref}
        id={id}
        aria-invalid={!!error}
        aria-describedby={error ? id + '-error' : undefined}
        className={fieldControl + (error ? ' border-[#ba1a1a] ring-2 ring-[#ba1a1a]/15' : '')}
        {...inputProps}
      />
      {error && <p id={id + '-error'} className="mt-1.5 text-xs text-[#ba1a1a]">{error}</p>}
    </div>
  )
})

function ShopNotice({ tone, children }: { tone: 'error' | 'info' | 'success' | 'warning'; children: React.ReactNode }) {
  const styles = {
    error: 'border-[#f0c0b7] bg-[#fff5f2] text-[#8e1200]',
    info: 'border-[#d9e3f6] bg-[#eff4ff] text-[#273d62]',
    success: 'border-[#b9e2d0] bg-[#effbf4] text-[#005236]',
    warning: 'border-[#f0d9ac] bg-[#fff8e8] text-[#754617]',
  }
  return <div role={tone === 'error' ? 'alert' : 'status'} className={'rounded-xl border px-4 py-3 text-sm leading-6 ' + styles[tone]}>{children}</div>
}

const primaryAction = 'flex min-h-12 w-full items-center justify-center gap-2 rounded-lg bg-gradient-to-br from-[#d73b20] to-[#b32007] px-4 py-3 text-sm font-semibold text-white shadow-[0_14px_24px_-14px_rgba(183,35,10,0.55)] transition hover:brightness-95 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#b32007] disabled:cursor-not-allowed disabled:opacity-50'
const secondaryAction = 'flex min-h-11 w-full items-center justify-center gap-2 rounded-lg border border-[#d9e3f6] bg-white px-4 py-2 text-sm font-semibold text-[#5b403b] transition hover:border-[#b32007] hover:text-[#b32007] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#b32007] disabled:cursor-not-allowed disabled:opacity-50'