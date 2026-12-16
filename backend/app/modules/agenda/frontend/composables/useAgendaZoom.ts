/**
 * Shared zoom state for the desktop agenda grids (week and day views).
 *
 * Four discrete 15-minute slot heights (18 / 28 / 40 / 56 px). Defaults to
 * the global UI density (compact → 18 px, comfortable → 28 px) until the
 * user picks a zoom level, which is persisted per browser in `localStorage`
 * under `agenda:zoom`.
 */
export const AGENDA_ZOOM_LEVELS = [18, 28, 40, 56] as const
export const AGENDA_ZOOM_STORAGE_KEY = 'agenda:zoom'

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

  function reloadFromStorage(): void {
    customLevel.value = readStoredZoomIndex()
    hydrated.value = true
  }

  if (import.meta.client && !hydrated.value) {
    reloadFromStorage()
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
    if (event.deltaY < 0) zoomIn()
    else if (event.deltaY > 0) zoomOut()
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
    reloadFromStorage
  }
}
