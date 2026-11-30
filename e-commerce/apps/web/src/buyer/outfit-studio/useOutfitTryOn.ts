import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ApiError,
  api,
  type TryOnJob,
  type TryOnMannequin,
  type TryOnQuota,
} from '../../shared/api/client'
import {
  DEFAULT_MANNEQUINS,
  OUTFIT_SCENARIOS,
  type OutfitScenario,
  type StudioProduct,
} from './catalogPresets'

export type StageMode = '2d' | 'ai'

export type TryOnFeedback = {
  tone: 'info' | 'success' | 'warning' | 'error'
  text: string
}

const POLL_INTERVAL_MS = 1500
const MAX_POLL_ATTEMPTS = 20

function initialSelection(scenario: OutfitScenario): Record<string, string> {
  const map: Record<string, string> = {}
  for (const group of scenario.slots) {
    if (group.candidates[0]) map[group.slot] = group.candidates[0].id
  }
  return map
}

/** Quản lý toàn bộ trạng thái Bảng phối 2D ($0 ở client) và luồng gọi AI Try-On theo yêu cầu. */
export function useOutfitTryOn() {
  const [scenarioId, setScenarioId] = useState<string>(OUTFIT_SCENARIOS[0].id)
  const scenario = useMemo(
    () => OUTFIT_SCENARIOS.find((s) => s.id === scenarioId) ?? OUTFIT_SCENARIOS[0],
    [scenarioId],
  )

  const [budget, setBudget] = useState<number>(scenario.defaultBudget)
  const [selectedBySlot, setSelectedBySlot] = useState<Record<string, string>>(() => initialSelection(scenario))
  const [ownedSlots, setOwnedSlots] = useState<Record<string, boolean>>({})
  const [mannequinId, setMannequinId] = useState<string>(scenario.defaultMannequinId)
  const [stageMode, setStageMode] = useState<StageMode>('2d')
  const [swapCount, setSwapCount] = useState<number>(0)

  const [mannequins, setMannequins] = useState<TryOnMannequin[]>(DEFAULT_MANNEQUINS)
  const [cutoutMap, setCutoutMap] = useState<Record<string, string>>({})
  const [quota, setQuota] = useState<TryOnQuota | null>(null)
  const [activeJob, setActiveJob] = useState<TryOnJob | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [feedback, setFeedback] = useState<TryOnFeedback | null>(null)

  const pollTimerRef = useRef<number | null>(null)
  const mountedRef = useRef(true)

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current)
      pollTimerRef.current = null
    }
  }, [])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      stopPolling()
    }
  }, [stopPolling])

  // Tải danh sách người mẫu chuẩn + hạn mức ngày của user 1 lần khi vào phòng phối đồ.
  useEffect(() => {
    let cancelled = false
    api.tryonMannequins()
      .then((res) => { if (!cancelled && res.items.length > 0) setMannequins(res.items) })
      .catch(() => { /* giữ danh sách mặc định để UI 2D vẫn dùng mượt offline */ })

    api.tryonQuota()
      .then((q) => { if (!cancelled) setQuota(q) })
      .catch(() => { /* bỏ qua nếu chưa kết nối backend */ })

    return () => { cancelled = true }
  }, [])

  // Tải hàng loạt URL ảnh PNG tách nền (cutout_url) cho tất cả sản phẩm trong kịch bản hiện tại.
  useEffect(() => {
    let cancelled = false
    const allIds = scenario.slots.flatMap((g) => g.candidates.map((c) => c.id))
    if (allIds.length === 0) return
    api.tryonCutouts(allIds)
      .then((res) => {
        if (cancelled) return
        const next: Record<string, string> = {}
        for (const item of res.items) {
          if (item.status === 'ready' && item.cutout_url) {
            next[item.product_id] = item.cutout_url
          }
        }
        setCutoutMap(next)
      })
      .catch(() => { /* dùng ảnh minh họa tách nền cục bộ */ })
    return () => { cancelled = true }
  }, [scenario])

  const changeScenario = useCallback((nextId: string) => {
    const target = OUTFIT_SCENARIOS.find((s) => s.id === nextId)
    if (!target) return
    stopPolling()
    setScenarioId(target.id)
    setBudget(target.defaultBudget)
    setSelectedBySlot(initialSelection(target))
    setOwnedSlots({})
    setMannequinId(target.defaultMannequinId)
    setActiveJob(null)
    setStageMode('2d')
    setFeedback(null)
  }, [stopPolling])

  const selectedItems = useMemo(() => {
    return scenario.slots
      .map((group) => {
        const pid = selectedBySlot[group.slot]
        const product = group.candidates.find((c) => c.id === pid) ?? group.candidates[0]
        if (!product) return null
        const resolvedCutout = cutoutMap[product.id] ?? product.cutoutImageUrl ?? null
        return {
          group,
          product: {
            ...product,
            imageUrl: resolvedCutout ?? product.imageUrl,
          } as StudioProduct,
          hasRemoteCutout: Boolean(resolvedCutout),
          owned: Boolean(ownedSlots[group.slot]),
        }
      })
      .filter((x): x is NonNullable<typeof x> => x !== null)
  }, [scenario, selectedBySlot, cutoutMap, ownedSlots])

  const totalCost = useMemo(
    () => selectedItems.reduce((sum, entry) => sum + (entry.owned ? 0 : entry.product.price), 0),
    [selectedItems],
  )
  const overBudgetBy = Math.max(0, totalCost - budget)
  const wearableCount = useMemo(
    () => selectedItems.filter((entry) => entry.group.wearable).length,
    [selectedItems],
  )

  /** Đổi món trên bảng 2D: 0ms, 0 request AI.
   *  Nếu chỉ đổi phụ kiện (túi/giày) trong khi đang xem ảnh AI -> giữ nguyên ảnh người mẫu, chỉ cập nhật thẻ phụ kiện!
   */
  const selectCandidate = useCallback((slot: string, productId: string, isWearable: boolean) => {
    setSelectedBySlot((prev) => ({ ...prev, [slot]: productId }))
    setSwapCount((c) => c + 1)
    if (isWearable) {
      stopPolling()
      setStageMode('2d')
      setFeedback(null)
    }
  }, [stopPolling])

  const toggleOwnedSlot = useCallback((slot: string) => {
    setOwnedSlots((prev) => ({ ...prev, [slot]: !prev[slot] }))
  }, [])

  const changeMannequin = useCallback((nextMannequinId: string) => {
    setMannequinId(nextMannequinId)
    setStageMode('2d')
    setFeedback(null)
  }, [])

  const pollJob = useCallback((jobId: string, attempt: number) => {
    if (!mountedRef.current) return
    if (attempt >= MAX_POLL_ATTEMPTS) {
      setIsSubmitting(false)
      setStageMode('2d')
      setFeedback({
        tone: 'warning',
        text: 'Ảnh mặc thử AI xử lý lâu hơn dự kiến. Bạn có thể tiếp tục phối trên bảng 2D rồi kiểm tra lại sau.',
      })
      return
    }
    pollTimerRef.current = window.setTimeout(async () => {
      try {
        const updated = await api.getTryonJob(jobId)
        if (!mountedRef.current) return
        setActiveJob(updated)
        setQuota(updated.quota)
        if (updated.status === 'completed' && updated.result_url) {
          setIsSubmitting(false)
          setStageMode('ai')
          setFeedback({ tone: 'success', text: 'Đã tạo xong ảnh mặc thử trên người mẫu.' })
          return
        }
        if (updated.status === 'failed') {
          setIsSubmitting(false)
          setStageMode('2d')
          setFeedback({
            tone: 'warning',
            text: updated.error_detail ?? 'Không thể tạo ảnh mặc thử lúc này. Lượt dùng hôm nay của bạn không bị trừ.',
          })
          return
        }
        pollJob(jobId, attempt + 1)
      } catch (err) {
        if (!mountedRef.current) return
        setIsSubmitting(false)
        setStageMode('2d')
        setFeedback({
          tone: 'error',
          text: err instanceof ApiError ? err.message : 'Mất kết nối khi kiểm tra trạng thái ảnh mặc thử.',
        })
      }
    }, POLL_INTERVAL_MS)
  }, [])

  /** Chỉ gọi AI Try-On khi user chủ động bấm nút "Mặc thử lên người mẫu". */
  const triggerAiTryOn = useCallback(async () => {
    if (isSubmitting) return
    if (wearableCount === 0) {
      setFeedback({
        tone: 'warning',
        text: 'Cần ít nhất một món mặc lên thân (váy, áo hoặc quần) để mặc thử AI.',
      })
      return
    }

    stopPolling()
    setIsSubmitting(true)
    setFeedback({ tone: 'info', text: 'Đang kiểm tra ảnh đã lưu sẵn và chuẩn bị mặc thử...' })

    try {
      const job = await api.createTryonJob({
        mannequin_id: mannequinId,
        items: selectedItems.map((entry) => ({
          product_id: entry.product.id,
          slot: entry.group.slot,
        })),
      })
      if (!mountedRef.current) return
      setActiveJob(job)
      setQuota(job.quota)

      if (job.status === 'completed' && job.result_url) {
        setIsSubmitting(false)
        setStageMode('ai')
        setFeedback({
          tone: 'success',
          text: job.cache_hit
            ? 'Dùng ảnh đã lưu sẵn cho bộ đồ này — không trừ lượt dùng hôm nay.'
            : 'Đã tạo xong ảnh mặc thử trên người mẫu.',
        })
        return
      }

      if (job.fallback_to_2d || job.status === 'failed') {
        setIsSubmitting(false)
        setStageMode('2d')
        setFeedback({
          tone: 'warning',
          text: job.error_detail ?? 'Dịch vụ GPU tạm bận — giữ nguyên bảng phối 2D và không trừ lượt hôm nay.',
        })
        return
      }

      setFeedback({ tone: 'info', text: 'Đang ghép trang phục lên người mẫu trên máy chủ GPU...' })
      pollJob(job.id, 0)
    } catch (err) {
      if (!mountedRef.current) return
      setIsSubmitting(false)
      setStageMode('2d')
      if (err instanceof ApiError && err.status === 429) {
        setQuota((prev) => (prev ? { ...prev, remaining: 0, used_today: prev.daily_limit } : prev))
        setFeedback({
          tone: 'warning',
          text: err.message,
        })
        return
      }
      setFeedback({
        tone: 'error',
        text: err instanceof ApiError ? err.message : 'Không kết nối được dịch vụ mặc thử AI. Bạn vẫn có thể đổi đồ trên bảng 2D.',
      })
    }
  }, [isSubmitting, wearableCount, stopPolling, mannequinId, selectedItems, pollJob])

  return {
    scenarios: OUTFIT_SCENARIOS,
    scenario,
    changeScenario,
    budget,
    setBudget,
    totalCost,
    overBudgetBy,
    selectedItems,
    swapCount,
    mannequins,
    mannequinId,
    changeMannequin,
    quota,
    stageMode,
    setStageMode,
    activeJob,
    isSubmitting,
    feedback,
    selectCandidate,
    toggleOwnedSlot,
    triggerAiTryOn,
  }
}
