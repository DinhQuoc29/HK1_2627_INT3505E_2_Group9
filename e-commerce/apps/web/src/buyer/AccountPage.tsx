import { lazy, Suspense } from 'react'
import { SellerAccountPage } from '../seller/SellerAccountPage'
import { useAuth } from '../shared/auth/AuthContext'
import { AppShell } from '../shared/layout/AppShell'
import { AccountSignInMethods } from '../shared/auth/components/AccountSignInMethods'
import { ChangePasswordForm } from '../shared/auth/components/ChangePasswordForm'
import { Spinner } from '../shared/auth/components/ui'
import { roleLabel } from '../shared/auth/roles'

const BuyerAccountProfile = lazy(() => import('./BuyerAccountProfile'))

export default function AccountPage() {
  const { user } = useAuth()
  if (!user) return null
  if (user.role === 'seller') return <SellerAccountPage key={user.id} user={user} />
  if (user.role === 'buyer') {
    return (
      <Suspense fallback={<div className="grid min-h-full place-items-center"><Spinner label="Đang tải hồ sơ…" /></div>}>
        <BuyerAccountProfile key={user.id} user={user} />
      </Suspense>
    )
  }
  const initials = user.full_name.split(/\s+/).slice(-2).map((w) => w[0]).join('').toUpperCase()

  return (
    <AppShell>
        <section className="rounded-2xl border border-zinc-200 bg-white p-4 shadow-sm sm:p-6 dark:border-zinc-800 dark:bg-zinc-900">
          <div className="flex items-center gap-4">
            <span className="grid size-12 shrink-0 place-items-center rounded-full bg-brand-100 text-lg font-bold text-brand-700 sm:size-14" aria-hidden>{initials}</span>
            <div className="min-w-0 wrap-anywhere">
              <h1 className="text-xl font-bold tracking-tight">Xin chào, {user.full_name}</h1>
              <p className="text-sm text-zinc-500">{user.email}</p>
            </div>
          </div>
          <dl className="mt-6 grid gap-4 text-sm sm:grid-cols-2">
            <div><dt className="text-zinc-500">Vai trò</dt><dd className="mt-0.5 font-medium">{roleLabel[user.role]}</dd></div>
            <div><dt className="text-zinc-500">Email</dt><dd className="mt-0.5 font-medium">{user.email_verified ? 'Đã xác minh' : 'Chưa xác minh'}</dd></div>
            <div><dt className="text-zinc-500">Tham gia từ</dt><dd className="mt-0.5 font-medium">{new Date(user.created_at).toLocaleDateString('vi-VN')}</dd></div>
          </dl>
        </section>

        <AccountSignInMethods />
        <ChangePasswordForm />
    </AppShell>
  )
}
