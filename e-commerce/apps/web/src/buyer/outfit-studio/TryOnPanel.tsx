import { Link } from 'react-router-dom'
import type { TryOnMannequin, TryOnQuota } from '../../shared/api/client'
import type { TryOnFeedback } from './useOutfitTryOn'

type Props = {
  mannequins: TryOnMannequin[]
  mannequinId: string
  onChangeMannequin: (id: string) => void
  quota: TryOnQuota | null
  isAuthenticated?: boolean
  isSubmitting: boolean
  feedback: TryOnFeedback | null
  onTriggerTryOn: () => void
}

const toneClasses: Record<TryOnFeedback['tone'], string> = {
  info: 'border-zinc-200 bg-zinc-50 text-zinc-700 dark:border-zinc-700 dark:bg-zinc-800/70 dark:text-zinc-200',
  success: 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/50 dark:text-emerald-200',
  warning: 'border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/50 dark:text-amber-200',
  error: 'border-red-200 bg-red-50 text-red-800 dark:border-red-900/60 dark:bg-red-950/50 dark:text-red-200',
}

/** Bảng chọn người mẫu chuẩn, theo dõi hạn mức lượt mặc thử AI mỗi ngày và nút kích hoạt GPU theo yêu cầu. */
export function TryOnPanel({
  mannequins,
  mannequinId,
  onChangeMannequin,
  quota,
  isAuthenticated = true,
  isSubmitting,
  feedback,
  onTriggerTryOn,
}: Props) {
  const quotaExhausted = quota !== null && quota.remaining <= 0

  return (
    <section
      aria-label="Mặc thử AI lên người mẫu"
      className="rounded-2xl border border-zinc-200 bg-white p-5 dark:border-zinc-800 dark:bg-zinc-900"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
            Xem thử trên người mẫu AI
          </h2>
          <p className="text-xs text-zinc-500 dark:text-zinc-400">
            Chỉ tạo ảnh AI khi bạn đã chọn xong bộ ưng ý trên bảng 2D.
          </p>
        </div>

        {quota && (
          <div className="rounded-full border border-zinc-200 bg-zinc-50 px-3 py-1 text-xs font-medium text-zinc-700 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">
            Còn <span className="font-semibold text-zinc-950 dark:text-white">{quota.remaining}/{quota.daily_limit}</span> lượt hôm nay
          </div>
        )}
      </div>

      {/* Chọn 1 trong 4 người mẫu chuẩn cố định */}
      <div className="mt-4">
        <p id="tryon-mannequin-label" className="block text-xs font-medium text-zinc-700 dark:text-zinc-300">
          Người mẫu chuẩn
        </p>
        <div role="group" aria-labelledby="tryon-mannequin-label" className="mt-2 grid grid-cols-2 gap-2">
          {mannequins.map((m) => {
            const active = m.id === mannequinId
            return (
              <button
                key={m.id}
                type="button"
                aria-pressed={active}
                onClick={() => onChangeMannequin(m.id)}
                className={`rounded-xl border px-3 py-2 text-left text-xs font-medium transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 ${
                  active
                    ? 'border-zinc-900 bg-zinc-900 text-white dark:border-zinc-100 dark:bg-zinc-100 dark:text-zinc-950'
                    : 'border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-300 dark:hover:bg-zinc-800'
                }`}
              >
                {m.name}
              </button>
            )
          })}
        </div>
      </div>

      {/* Nút hành động chính */}
      <div className="mt-4 flex flex-wrap items-center gap-3">
        {isAuthenticated ? (
          <button
            type="button"
            onClick={onTriggerTryOn}
            disabled={isSubmitting || quotaExhausted}
            className="inline-flex min-h-11 flex-1 items-center justify-center rounded-xl bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-brand-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isSubmitting
              ? 'Đang tạo ảnh mặc thử...'
              : quotaExhausted
                ? 'Đã hết lượt AI hôm nay'
                : 'Mặc thử lên người mẫu'}
          </button>
        ) : (
          <Link
            to="/login"
            className="inline-flex min-h-11 flex-1 items-center justify-center rounded-xl bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-brand-700"
          >
            Đăng nhập để dùng Mặc thử AI (5 lượt/ngày)
          </Link>
        )}
      </div>

      {feedback && (
        <div
          role={feedback.tone === 'error' || feedback.tone === 'warning' ? 'alert' : 'status'}
          className={`mt-3 rounded-xl border px-3.5 py-2.5 text-xs leading-relaxed ${toneClasses[feedback.tone]}`}
        >
          {feedback.text}
        </div>
      )}
    </section>
  )
}
