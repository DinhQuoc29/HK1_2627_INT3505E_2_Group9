import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../shared/auth/AuthContext'
import { Logo } from '../../shared/auth/components/AuthLayout'
import { AppShell } from '../../shared/layout/AppShell'
import { formatVnd } from './catalogPresets'
import { OutfitCanvas2D } from './OutfitCanvas2D'
import { SlotCarousel } from './SlotCarousel'
import { TryOnPanel } from './TryOnPanel'
import { useOutfitTryOn } from './useOutfitTryOn'

function GuestHeader() {
  return (
    <header className="border-b border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
      <div className="mx-auto flex min-h-16 max-w-6xl items-center justify-between gap-3 px-5 py-2">
        <Link to="/outfit-studio" aria-label="Trang phối đồ"><Logo /></Link>
        <div className="flex items-center gap-2 text-sm">
          <Link
            to="/login"
            className="rounded-xl border border-zinc-300 px-3.5 py-2 font-medium text-zinc-700 transition hover:bg-zinc-50 dark:border-zinc-700 dark:text-zinc-200 dark:hover:bg-zinc-800"
          >
            Đăng nhập
          </Link>
          <Link
            to="/register"
            className="rounded-xl bg-brand-600 px-3.5 py-2 font-semibold text-white transition hover:bg-brand-700"
          >
            Đăng ký
          </Link>
        </div>
      </div>
    </header>
  )
}

export default function OutfitStudioPage() {
  const { user, status } = useAuth()
  const studio = useOutfitTryOn()
  const budgetRatio = studio.budget > 0 ? Math.min(100, Math.round((studio.totalCost / studio.budget) * 100)) : 100
  const isOverBudget = studio.overBudgetBy > 0

  useEffect(() => {
    const prev = document.title
    document.title = 'E-Market – Phòng phối đồ 2D & Mặc thử AI'
    return () => { document.title = prev }
  }, [])

  const content = (
    <>
      {/* Đầu trang: chọn dịp mặc + thanh ngân sách trực tiếp */}
      <section className="flex flex-col gap-4 rounded-3xl border border-zinc-200 bg-white p-6 dark:border-zinc-800 dark:bg-zinc-900">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-xl">
            <h1 className="text-2xl font-bold tracking-tight text-zinc-950 dark:text-white">
              Phòng phối đồ 2D & mặc thử AI
            </h1>
            <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">
              {studio.scenario.occasion}. Đổi thoải mái từng món trên bảng 2D theo ngân sách trước khi bấm mặc thử AI.
            </p>
          </div>

          {/* Bộ chuyển tình huống */}
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Chọn tình huống phối đồ">
            {studio.scenarios.map((sc) => {
              const active = sc.id === studio.scenario.id
              return (
                <button
                  key={sc.id}
                  type="button"
                  aria-pressed={active}
                  onClick={() => studio.changeScenario(sc.id)}
                  className={`rounded-xl px-3.5 py-2 text-xs font-semibold transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 ${
                    active
                      ? 'bg-brand-600 text-white'
                      : 'border border-zinc-200 bg-zinc-50 text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200 dark:hover:bg-zinc-700'
                  }`}
                >
                  {sc.title}
                </button>
              )
            })}
          </div>
        </div>

        {/* Thanh tổng ngân sách live */}
        <div className="grid gap-3 border-t border-zinc-100 pt-4 sm:grid-cols-[15rem_minmax(0,1fr)] sm:items-center dark:border-zinc-800">
          <div>
            <label htmlFor="outfit-budget-input" className="block text-xs font-medium text-zinc-600 dark:text-zinc-400">
              Tổng ngân sách tối đa (VND)
            </label>
            <input
              id="outfit-budget-input"
              type="number"
              min={100000}
              step={50000}
              value={studio.budget}
              onChange={(e) => {
                const v = Number(e.target.value)
                if (Number.isFinite(v) && v >= 0) studio.setBudget(v)
              }}
              className="mt-1 w-full rounded-xl border border-zinc-300 bg-white px-3 py-2 text-sm font-semibold text-zinc-900 focus:border-brand-500 focus:outline-none dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-100"
            />
          </div>

          <div className="space-y-1.5">
            <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
              <span className="text-zinc-600 dark:text-zinc-400">
                Tổng tiền bộ đang chọn:{' '}
                <strong className={isOverBudget ? 'text-red-600 dark:text-red-400' : 'text-zinc-950 dark:text-white'}>
                  {formatVnd(studio.totalCost)}
                </strong>
              </span>
              <span className={`text-xs font-semibold ${isOverBudget ? 'text-red-600 dark:text-red-400' : 'text-emerald-700 dark:text-emerald-400'}`}>
                {isOverBudget
                  ? `Vượt ngân sách ${formatVnd(studio.overBudgetBy)}`
                  : `Còn dư ${formatVnd(studio.budget - studio.totalCost)}`}
              </span>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800">
              <div
                className={`h-full rounded-full transition-all duration-200 ${
                  isOverBudget ? 'bg-red-500' : 'bg-emerald-500'
                }`}
                style={{ width: `${budgetRatio}%` }}
              />
            </div>
          </div>
        </div>
      </section>

      {/* Bố cục chính 2 cột bất đối xứng: Sân khấu 2D/AI (trái) + Tủ chọn món theo slot (phải) */}
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.15fr)_minmax(21rem,0.85fr)]">
        <div className="space-y-5">
          <OutfitCanvas2D
            gender={studio.scenario.gender}
            items={studio.selectedItems}
            stageMode={studio.stageMode}
            onStageModeChange={studio.setStageMode}
            activeJob={studio.activeJob}
            isSubmitting={studio.isSubmitting}
            swapCount={studio.swapCount}
          />
          <TryOnPanel
            mannequins={studio.mannequins}
            mannequinId={studio.mannequinId}
            onChangeMannequin={studio.changeMannequin}
            quota={studio.quota}
            isAuthenticated={Boolean(user)}
            isSubmitting={studio.isSubmitting}
            feedback={studio.feedback}
            onTriggerTryOn={studio.triggerAiTryOn}
          />
        </div>

        <SlotCarousel
          slots={studio.scenario.slots}
          selectedItems={studio.selectedItems}
          onSelect={studio.selectCandidate}
          onToggleOwned={studio.toggleOwnedSlot}
        />
      </div>
    </>
  )

  if (status === 'loading') {
    return (
      <div className="flex min-h-full items-center justify-center bg-zinc-50 text-sm text-zinc-500 dark:bg-zinc-950">
        Đang tải phòng phối đồ...
      </div>
    )
  }

  if (user) return <AppShell width="max-w-6xl">{content}</AppShell>

  return (
    <div className="min-h-full bg-zinc-50 dark:bg-zinc-950">
      <GuestHeader />
      <main className="mx-auto max-w-6xl space-y-6 px-5 py-10">{content}</main>
    </div>
  )
}
