import { useState } from 'react'
import type { TryOnJob } from '../../shared/api/client'
import { formatVnd, MANNEQUIN_BASE_IMAGES, type OutfitZone, type StudioProduct, type StudioSlotGroup } from './catalogPresets'
import type { StageMode } from './useOutfitTryOn'

export type SelectedStudioEntry = {
  group: StudioSlotGroup
  product: StudioProduct
  hasRemoteCutout: boolean
  owned: boolean
}

type Props = {
  gender: 'female' | 'male'
  items: SelectedStudioEntry[]
  stageMode: StageMode
  onStageModeChange: (mode: StageMode) => void
  activeJob: TryOnJob | null
  isSubmitting: boolean
  swapCount: number
}

type AnchorBox = {
  top: string
  left: string
  width: string
  height: string
  zIndex: number
  align?: 'start' | 'end'
}

/** Tọa độ ghép trọn bộ trực tiếp lên ma-nơ-canh:
 *  - Áo/váy/quần căn theo tâm cổ/vai `topAnchorX` đúng trục giữa ma-nơ-canh.
 *  - Túi xách móc quai vào bàn tay phải ma-nơ-canh.
 *  - Giày dùng ảnh đôi tách trái/phải (`onFootCutoutUrl`) mang trực tiếp lên 2 bàn chân (zIndex 17 nằm dưới gấu quần 18).
 */
const MANNEQUIN_ANCHORS: Record<'female' | 'male', Record<OutfitZone, AnchorBox>> = {
  female: {
    overall: { top: '19%', left: '50%', width: '46%', height: '59%', zIndex: 20, align: 'start' },
    upper: { top: '19%', left: '50%', width: '42%', height: '30%', zIndex: 22, align: 'start' },
    lower: { top: '42%', left: '50%', width: '36%', height: '42%', zIndex: 18, align: 'start' },
    accessory: { top: '52%', left: '68%', width: '21%', height: '23%', zIndex: 25, align: 'start' },
    shoes: { top: '87.5%', left: '50%', width: '22%', height: '8.8%', zIndex: 17, align: 'end' },
  },
  male: {
    overall: { top: '18%', left: '50%', width: '50%', height: '68%', zIndex: 20, align: 'start' },
    upper: { top: '17.5%', left: '50%', width: '48%', height: '34%', zIndex: 22, align: 'start' },
    lower: { top: '45%', left: '50%', width: '40%', height: '48%', zIndex: 18, align: 'start' },
    accessory: { top: '52%', left: '70%', width: '21%', height: '23%', zIndex: 25, align: 'start' },
    shoes: { top: '87.2%', left: '50%', width: '31%', height: '9.5%', zIndex: 17, align: 'end' },
  },
}

function ProductImage({
  product,
  srcOverride,
  className,
}: {
  product: StudioProduct
  srcOverride?: string
  className: string
}) {
  const initialSrc = srcOverride ?? product.imageUrl
  const [src, setSrc] = useState(initialSrc)
  const [lastUrl, setLastUrl] = useState(initialSrc)
  if (lastUrl !== initialSrc) {
    setLastUrl(initialSrc)
    setSrc(initialSrc)
  }
  return (
    <img
      src={src}
      alt={product.name}
      referrerPolicy="no-referrer"
      onError={() => {
        if (src !== product.imageUrl) setSrc(product.imageUrl)
        else if (src !== product.fallbackImageUrl) setSrc(product.fallbackImageUrl)
      }}
      className={className}
    />
  )
}

/** Một món PNG tách nền nổi trực tiếp trên nền Lookbook sáng (không khung trắng vuông thô). */
function LookbookCutoutPiece({
  entry,
  sizeClass,
  compact = false,
}: {
  entry: SelectedStudioEntry
  sizeClass: string
  compact?: boolean
}) {
  return (
    <figure className="group relative flex flex-col items-center">
      <div className={`relative flex items-center justify-center ${sizeClass}`}>
        <ProductImage
          product={entry.product}
          className="max-h-full max-w-full object-contain drop-shadow-[0_16px_24px_rgba(24,24,27,0.16)] transition-transform duration-200 group-hover:scale-[1.03]"
        />
        {entry.owned && (
          <span className="absolute right-0 top-0 rounded-full bg-zinc-900/85 px-2 py-0.5 text-[11px] font-medium text-white">
            Đã có sẵn
          </span>
        )}
      </div>
      <figcaption className={`mt-2 text-center ${compact ? 'max-w-[10rem]' : 'max-w-[14rem]'}`}>
        <span className="block truncate text-xs font-semibold text-zinc-800">
          {entry.product.name}
        </span>
        <span className="block text-[11px] text-zinc-500">
          {entry.owned ? 'Không tính vào ngân sách' : `${entry.product.brand} · ${formatVnd(entry.product.price)}`}
        </span>
      </figcaption>
    </figure>
  )
}

/** Sân khấu 2D: mặc định là Bảng phối Lookbook PNG tách nền sạch (không bao giờ lệch góc)
 *  + tab Ma-nơ-canh 2D (căn đúng tâm vùng cổ/vai `topAnchorX`, tách giày sang cạnh túi)
 *  + tab Ảnh mặc thử AI (CatVTON).
 */
export function OutfitCanvas2D({
  gender,
  items,
  stageMode,
  onStageModeChange,
  activeJob,
  isSubmitting,
  swapCount,
}: Props) {
  const [view2DStyle, setView2DStyle] = useState<'lookbook' | 'mannequin'>('lookbook')
  const [garmentScale, setGarmentScale] = useState<number>(100)
  const [garmentOffsetY, setGarmentOffsetY] = useState<number>(0)

  const overall = items.find((e) => e.product.zone === 'overall')
  const upper = items.find((e) => e.product.zone === 'upper')
  const lower = items.find((e) => e.product.zone === 'lower')
  const sideItems = items.filter((e) => !e.group.wearable) // Giày + Túi xách + Phụ kiện

  const hasAiImage = Boolean(activeJob?.status === 'completed' && activeJob.result_url)
  const showAi = stageMode === 'ai' && hasAiImage
  const anchors = MANNEQUIN_ANCHORS[gender]

  return (
    <section
      aria-label="Bảng phối đồ trực quan"
      className="overflow-hidden rounded-3xl border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900"
    >
      {/* Thanh chuyển đổi chế độ xem */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-200 px-5 py-3 dark:border-zinc-800">
        <div role="tablist" aria-label="Chế độ xem bộ đồ" className="inline-flex rounded-xl bg-zinc-100 p-1 dark:bg-zinc-800">
          <button
            type="button"
            role="tab"
            aria-selected={!showAi && view2DStyle === 'lookbook'}
            onClick={() => { onStageModeChange('2d'); setView2DStyle('lookbook') }}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
              !showAi && view2DStyle === 'lookbook'
                ? 'bg-white text-zinc-900 shadow-xs dark:bg-zinc-900 dark:text-zinc-100'
                : 'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100'
            }`}
          >
            Bảng phối Lookbook
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={!showAi && view2DStyle === 'mannequin'}
            onClick={() => { onStageModeChange('2d'); setView2DStyle('mannequin') }}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
              !showAi && view2DStyle === 'mannequin'
                ? 'bg-white text-zinc-900 shadow-xs dark:bg-zinc-900 dark:text-zinc-100'
                : 'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100'
            }`}
          >
            Ma-nơ-canh 2D
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={showAi}
            disabled={!hasAiImage}
            onClick={() => onStageModeChange('ai')}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-45 ${
              showAi
                ? 'bg-white text-zinc-900 shadow-xs dark:bg-zinc-900 dark:text-zinc-100'
                : 'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100'
            }`}
          >
            Ảnh mặc thử AI
          </button>
        </div>

        <div className="flex items-center gap-2 text-xs text-zinc-500 dark:text-zinc-400">
          {showAi && activeJob?.cache_hit ? (
            <span className="rounded-full bg-emerald-50 px-2.5 py-1 font-medium text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
              Ảnh đã lưu sẵn — không trừ lượt
            </span>
          ) : (
            <span>
              {swapCount > 0 ? `Đã đổi thử ${swapCount} lần trên 2D (0₫)` : 'Đổi món tự do trên bảng 2D — 0₫'}
            </span>
          )}
        </div>
      </div>

      {/* Khu vực sân khấu */}
      <div className="relative min-h-[32rem] bg-[#F7F6F3] bg-[radial-gradient(#dfddd7_1px,transparent_1px)] [background-size:20px_20px] p-6">
        {isSubmitting && (
          <div
            aria-live="polite"
            className="absolute inset-0 z-30 flex flex-col items-center justify-center bg-white/80 backdrop-blur-[2px] dark:bg-zinc-950/80"
          >
            <div className="h-9 w-9 animate-spin rounded-full border-3 border-zinc-200 border-t-brand-500 dark:border-zinc-700 dark:border-t-brand-500" />
            <p className="mt-3 text-sm font-semibold text-zinc-800 dark:text-zinc-100">
              Đang ghép trang phục lên người mẫu...
            </p>
            <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
              Thường mất khoảng 3–6 giây; nếu trùng bộ đã lưu sẽ hiện ngay lập tức.
            </p>
          </div>
        )}

        {showAi && activeJob?.result_url ? (
          <div className="grid items-center gap-6 sm:grid-cols-[minmax(0,1fr)_12rem]">
            <div className="flex flex-col items-center justify-center">
              <img
                src={activeJob.result_url}
                alt="Ảnh mặc thử AI trên người mẫu"
                className="max-h-[30rem] w-auto rounded-2xl border border-zinc-200 bg-white object-contain shadow-sm"
              />
            </div>

            <aside aria-label="Phụ kiện đi kèm" className="space-y-4 rounded-2xl border border-zinc-200/90 bg-white/90 p-4 backdrop-blur-[2px]">
              <p className="text-xs font-semibold text-zinc-800">
                Phụ kiện & giày phối kèm
              </p>
              <div className="space-y-4">
                {sideItems.map((acc) => (
                  <LookbookCutoutPiece key={acc.product.id} entry={acc} sizeClass="h-24 w-28" compact />
                ))}
              </div>
              <p className="text-[11px] leading-relaxed text-zinc-500">
                Đổi túi hoặc giày sẽ cập nhật ngay tại đây mà không tốn lượt mặc thử mới.
              </p>
            </aside>
          </div>
        ) : view2DStyle === 'lookbook' ? (
          /* CHẾ ĐỘ MẶC ĐỊNH: Bảng phối Lookbook PNG tách nền trong suốt sạch sẽ, không bao giờ lệch vai/chân */
          <div
            data-testid="lookbook-stage"
            className="grid min-h-[29rem] items-center gap-6 sm:grid-cols-[minmax(0,1.15fr)_minmax(11rem,0.85fr)]"
          >
            {/* Cột chính (trái): Váy liền HOẶC Áo + Quần/Chân váy nổi trực tiếp bằng PNG tách nền */}
            <div className="flex flex-col items-center justify-center gap-4">
              {overall ? (
                <LookbookCutoutPiece entry={overall} sizeClass="h-80 w-64" />
              ) : (
                <div className="flex flex-col items-center gap-3">
                  {upper && <LookbookCutoutPiece entry={upper} sizeClass="h-44 w-52" />}
                  {lower && <LookbookCutoutPiece entry={lower} sizeClass="h-48 w-48" />}
                </div>
              )}
            </div>

            {/* Cột phụ (phải): Túi xách + Giày tách nền PNG sạch, bố cục tạp chí */}
            <aside
              aria-label="Giày và phụ kiện phối kèm"
              className="flex flex-col items-center justify-center gap-6 rounded-2xl border border-zinc-200/80 bg-white/65 px-4 py-6 backdrop-blur-[2px]"
            >
              {sideItems.length > 0 ? (
                sideItems.map((entry) => (
                  <LookbookCutoutPiece
                    key={entry.product.id}
                    entry={entry}
                    sizeClass={entry.product.zone === 'shoes' ? 'h-28 w-36' : 'h-36 w-36'}
                    compact
                  />
                ))
              ) : (
                <p className="text-center text-xs text-zinc-500">
                  Giày và phụ kiện sẽ hiển thị gọn tại đây.
                </p>
              )}
            </aside>
          </div>
        ) : (
          /* CHẾ ĐỘ MA-NƠ-CANH 2D: ghép trọn bộ trong khung studio (áo/váy căn theo `topAnchorX`, túi treo tay, giày đặt sàn cạnh chân) */
          <div className="grid items-center gap-5 sm:grid-cols-[minmax(0,1fr)_12.5rem]">
            <div className="flex flex-col items-center">
              <div
                className="relative aspect-[3/4] w-full max-w-[24rem] overflow-hidden rounded-2xl bg-[#F7F6F3] shadow-inner ring-1 ring-zinc-200/90"
                data-testid="mannequin-stage"
              >
                <img
                  src={MANNEQUIN_BASE_IMAGES[gender]}
                  alt={gender === 'female' ? 'Ma-nơ-canh nữ chuẩn tỷ lệ' : 'Ma-nơ-canh nam chuẩn tỷ lệ'}
                  className="h-full w-full select-none object-contain"
                />

                {items.map((entry) => {
                  const box = anchors[entry.product.zone]
                  const isWearable = entry.group.wearable
                  const anchorX = isWearable ? (entry.product.topAnchorX ?? 50) : 50
                  const scaleFactor = isWearable ? garmentScale / 100 : 1
                  const yOffset = isWearable ? garmentOffsetY : 0
                  const wrapperBlend = entry.hasRemoteCutout ? '' : 'mix-blend-multiply'
                  const alignClass = box.align === 'end' ? 'items-end' : 'items-start'
                  const shadowClass =
                    entry.product.zone === 'shoes'
                      ? 'drop-shadow-[0_6px_8px_rgba(24,24,27,0.22)]'
                      : 'drop-shadow-[0_10px_16px_rgba(24,24,27,0.18)]'
                  const imgClass = entry.hasRemoteCutout
                    ? `max-h-full max-w-full object-contain ${shadowClass}`
                    : 'max-h-full max-w-full object-contain [mask-image:radial-gradient(ellipse_92%_92%_at_50%_50%,black_76%,transparent_100%)]'

                  const onFootSrc =
                    entry.product.zone === 'shoes' ? entry.product.onFootCutoutUrl : undefined

                  return (
                    <div
                      key={`${entry.group.slot}-${entry.product.id}`}
                      style={{
                        top: yOffset === 0 ? box.top : `calc(${box.top} + ${yOffset}%)`,
                        left: box.left,
                        width: box.width,
                        height: box.height,
                        zIndex: box.zIndex,
                        transformOrigin: `${anchorX}% top`,
                        transform: `translateX(-${anchorX}%) scale(${scaleFactor})`,
                      }}
                      className={`pointer-events-none absolute flex ${alignClass} justify-center transition-all duration-200 ${wrapperBlend}`}
                    >
                      <ProductImage product={entry.product} srcOverride={onFootSrc} className={imgClass} />
                    </div>
                  )
                })}
              </div>

              <div className="mt-3 flex w-full max-w-[24rem] flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-200/90 bg-white/95 px-3.5 py-2 text-[11px] text-zinc-600">
                <label className="flex items-center gap-2">
                  <span>Cỡ đồ</span>
                  <input
                    type="range"
                    min={80}
                    max={125}
                    value={garmentScale}
                    onChange={(e) => setGarmentScale(Number(e.target.value))}
                    className="h-1.5 w-20 accent-brand-500"
                  />
                  <span className="w-8 text-right font-semibold text-zinc-800">{garmentScale}%</span>
                </label>
                <label className="flex items-center gap-2">
                  <span>Lên/xuống</span>
                  <input
                    type="range"
                    min={-8}
                    max={8}
                    value={garmentOffsetY}
                    onChange={(e) => setGarmentOffsetY(Number(e.target.value))}
                    className="h-1.5 w-16 accent-brand-500"
                  />
                </label>
                {(garmentScale !== 100 || garmentOffsetY !== 0) && (
                  <button
                    type="button"
                    onClick={() => { setGarmentScale(100); setGarmentOffsetY(0) }}
                    className="font-semibold text-brand-600 hover:underline"
                  >
                    Đặt lại
                  </button>
                )}
              </div>
            </div>

            {/* Tóm tắt gọn các món đang phối trong khung ma-nơ-canh */}
            <aside aria-label="Danh sách món đang phối" className="space-y-3 rounded-2xl border border-zinc-200/90 bg-white/90 p-3.5 backdrop-blur-[2px]">
              <p className="text-xs font-semibold text-zinc-800">Đang phối trên mẫu</p>
              <ul className="space-y-2.5">
                {items.map((entry) => (
                  <li key={entry.product.id} className="flex items-center gap-2.5">
                    <div className="flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-zinc-200 bg-[#F7F6F3] p-1">
                      <ProductImage product={entry.product} className="max-h-full max-w-full object-contain" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-[11px] font-medium text-zinc-800">{entry.product.name}</p>
                      <p className="text-[11px] text-zinc-500">
                        {entry.owned ? 'Đã có sẵn' : formatVnd(entry.product.price)}
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
              <p className="border-t border-zinc-100 pt-2.5 text-[11px] leading-relaxed text-zinc-500">
                Áo/váy căn tâm vai, túi đeo tay và giày mang trực tiếp lên chân mẫu. Muốn vải ôm dáng thật 3D, bấm <strong>Mặc thử lên người mẫu</strong> bên dưới.
              </p>
            </aside>
          </div>
        )}
      </div>
    </section>
  )
}
