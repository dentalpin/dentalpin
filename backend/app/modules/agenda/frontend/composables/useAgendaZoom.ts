import { getCurrentInstance } from 'vue'

/**
 * Shared zoom state for the desktop agenda grids (week and day views).
 *
 * Four discrete 15-minute slot heights (18 / 28 / 40 / 56 px). Defaults to
 * the global UI density (compact → 18 px, comfortable → 28 px) until the
 * user picks a zoom level, which is persisted per browser in `localStorage`
 * under `agenda:zoom`.
 *
 * Hydration safety: `localStorage` is read only inside `onMounted` so SSR
 * and initial client hydration always agree on the density-based default.
 */
export const AGENDA_ZOOM_LEVELS = [18, 28, 40, 56] as const
export const AGENDA_ZOOM_STORAGE_KEY = 'agenda:zoom'
export const AGENDA_ZOOM_WHEEL_THRESHOLD = 60
export const AGENDA_ZOOM_WHEEL_IDLE_RESET_MS = 300

function clampZoomIndex(index: number): number {
  return Math.max(0, Math.min(AGENDA_ZOOM_LEVELS.length - 1, Math.round(index)))
}

function readStoredZoomIndex(): number | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = window.localStorage.getItem(AGENDA_ZOOM_STORAGE_KEY)
    if (raw === null) return null
    const parsed = Number.parseInt(raw, 10)
    if (!Number.isInteger(parsed)) return null
    if (parsed >= 0 && parsed < AGENDA_ZOOM_LEVELS.length) return parsed
    const byHeight = (AGENDA_ZOOM_LEVELS as readonly number[]).indexOf(parsed)
    return byHeight >= 0 ? byHeight : null
  } catch {
    return null
  }
}

function writeStoredZoomIndex(index: number): void {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.setItem(AGENDA_ZOOM_STORAGE_KEY, String(index))
  } catch {
    // Storage unavailable (private mode / quota / security policy) — keep in-memory state.
  }
}

export function useAgendaZoom() {
  const { density } = useDensity()

  const customLevel = useState<number | null>('agenda:zoom:level', () => null)
  const hydrated = useState<boolean>('agenda:zoom:hydrated', () => false)

  let wheelDeltaAccum = 0
  let lastWheelTimestamp = 0

  function reloadFromStorage(): void {
    customLevel.value = readStoredZoomIndex()
    hydrated.value = true
    wheelDeltaAccum = 0
    lastWheelTimestamp = 0
  }

  function resetWheelAccumulator(): void {
    wheelDeltaAccum = 0
    lastWheelTimestamp = 0
  }

  if (getCurrentInstance()) {
    onMounted(() => {
      if (!hydrated.value) {
        reloadFromStorage()
      }
    })
  }

  const defaultLevelIndex = computed(() => (density.value === 'compact' ? 0 : 1))
  const levelIndex = computed(() => customLevel.value ?? defaultLevelIndex.value)
  const slotHeight = computed(() => AGENDA_ZOOM_LEVELS[levelIndex.value] ?? 28)

  const canZoomOut = computed(() => levelIndex.value > 0)
  const canZoomIn = computed(() => levelIndex.value < AGENDA_ZOOM_LEVELS.length - 1)

  const zoomPercent = computed(() => Math.round((slotHeight.value / AGENDA_ZOOM_LEVELS[1]) * 100))

  function setLevel(index: number): void {
    const next = clampZoomIndex(index)
    customLevel.value = next
    hydrated.value = true
    writeStoredZoomIndex(next)
  }

  function zoomIn(): void {
    if (!canZoomIn.value) return
    setLevel(levelIndex.value + 1)
  }

  function zoomOut(): void {
    if (!canZoomOut.value) return
    setLevel(levelIndex.value - 1)
  }

  function handleWheelZoom(event: WheelEvent): void {
    if (!event.ctrlKey && !event.metaKey) return
    event.preventDefault()

    const now = Date.now()
    if (lastWheelTimestamp > 0 && now - lastWheelTimestamp > AGENDA_ZOOM_WHEEL_IDLE_RESET_MS) {
      wheelDeltaAccum = 0
    }
    lastWheelTimestamp = now

    // Reversing direction clears prior inertia so the gesture responds immediately.
    if (wheelDeltaAccum !== 0 && Math.sign(event.deltaY) !== Math.sign(wheelDeltaAccum)) {
      wheelDeltaAccum = 0
    }

    wheelDeltaAccum += event.deltaY

    if (Math.abs(wheelDeltaAccum) >= AGENDA_ZOOM_WHEEL_THRESHOLD) {
      if (wheelDeltaAccum < 0) zoomIn()
      else zoomOut()
      wheelDeltaAccum = 0
    }
  }

  return {
    levels: AGENDA_ZOOM_LEVELS,
    levelIndex,
    slotHeight,
    zoomPercent,
    canZoomIn,
    canZoomOut,
    setLevel,
    zoomIn,
    zoomOut,
    handleWheelZoom,
    resetWheelAccumulator,
    reloadFromStorage
  }
}
