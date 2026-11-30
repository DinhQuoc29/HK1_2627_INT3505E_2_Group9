import { formatVnd, type StudioSlotGroup } from './catalogPresets'
import type { SelectedStudioEntry } from './OutfitCanvas2D'

type Props = {
  slots: StudioSlotGroup[]
  selectedItems: SelectedStudioEntry[]
  onSelect: (slot: string, productId: string, isWearable: boolean) => void
  onToggleOwned: (slot: string) => void
}

/** Danh sách chọn & đổi món theo từng slot. Mỗi cú click cập nhật tức thì trên bảng 2D (0₫). */
export function SlotCarousel({ slots, selectedItems, onSelect, onToggleOwned }: Props) {
  const bySlot = new Map(selectedItems.map((entry) => [entry.group.slot, entry]))

  return (
    <section aria-label="Chọn món theo từng vị trí" className="space-y-4">
      {slots.map((group) => {
        const current = bySlot.get(group.slot)
        const isOwned = current?.owned ?? false
        return (
          <div
            key={group.slot}
            className="rounded-2xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900"
          >
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">{group.label}</h2>
                <p className="text-xs text-zinc-500 dark:text-zinc-400">
                  {group.wearable ? 'Mặc trực tiếp lên người mẫu khi bật AI' : 'Phối kèm trên bảng 2D'}
                </p>
              </div>
              <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-zinc-200 px-2.5 py-1 text-xs font-medium text-zinc-700 transition hover:bg-zinc-50 dark:border-zinc-700 dark:text-zinc-300 dark:hover:bg-zinc-800">
                <input
                  type="checkbox"
                  checked={isOwned}
                  onChange={() => onToggleOwned(group.slot)}
                  className="h-3.5 w-3.5 accent-brand-500"
                />
                <span>Đã có sẵn (0₫)</span>
              </label>
            </div>

            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-2">
              {group.candidates.map((cand) => {
                const isSelected = current?.product.id === cand.id
                return (
                  <button
                    key={cand.id}
                    type="button"
                    aria-pressed={isSelected}
                    onClick={() => onSelect(group.slot, cand.id, group.wearable)}
                    className={`flex items-center gap-2.5 rounded-xl border p-2 text-left transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 ${
                      isSelected
                        ? 'border-brand-500 bg-brand-50/60 ring-2 ring-brand-500/20 dark:border-brand-500 dark:bg-brand-900/20'
                        : 'border-zinc-200 bg-zinc-50/40 hover:border-zinc-300 hover:bg-zinc-50 dark:border-zinc-800 dark:bg-zinc-950/40 dark:hover:border-zinc-700 dark:hover:bg-zinc-800/70'
                    }`}
                  >
                    <img
                      src={cand.imageUrl}
                      alt=""
                      aria-hidden="true"
                      referrerPolicy="no-referrer"
                      onError={(e) => {
                        const target = e.currentTarget
                        if (target.src !== cand.fallbackImageUrl) target.src = cand.fallbackImageUrl
                      }}
                      className="h-12 w-12 shrink-0 rounded-lg bg-white object-contain p-0.5 dark:bg-zinc-900"
                    />
                    <div className="min-w-0 flex-1">
                      <span className="block truncate text-xs font-semibold text-zinc-900 dark:text-zinc-100">
                        {cand.name}
                      </span>
                      <span className="block truncate text-[11px] text-zinc-500 dark:text-zinc-400">
                        {cand.colorLabel}
                      </span>
                      <span className="mt-0.5 block text-xs font-semibold text-brand-700 dark:text-brand-100">
                        {isOwned && isSelected ? '0₫ (đã có)' : formatVnd(cand.price)}
                      </span>
                    </div>
                  </button>
                )
              })}
            </div>
          </div>
        )
      })}
    </section>
  )
}
