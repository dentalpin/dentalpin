import type { ApiResponse, ClinicalNote } from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'

interface CachedNotes {
  revision: number
  notes: ClinicalNote[]
}

interface InFlight {
  revision: number
  request?: Promise<ClinicalNote[]>
}

const inFlightRequests = new Map<string, InFlight>()

/**
 * Lazy, cached appointment notes loader for the agenda hover card.
 *
 * Calls the public `clinical_notes` HTTP endpoint directly (no cross-module
 * JS imports, preserving module isolation) and only fetches when the caller
 * confirms the appointment has notes via `useAppointmentNotesIndicator` AND
 * the user holds `clinical_notes.notes.read`.
 *
 * Cached notes are tied to the indicator's `revision`: every indicator
 * refetch (visible appointments changed, appointment modal closed) makes
 * them stale, so the next hover reloads them instead of showing old text.
 */
export function useAppointmentHoverNotes() {
  const api = useApi()
  const { can } = usePermissions()
  const notesIndicator = useAppointmentNotesIndicator()

  const cache = useState<Record<string, CachedNotes>>(
    'agenda:hover-notes:cache',
    () => ({})
  )
  const loadingIds = useState<Record<string, true>>(
    'agenda:hover-notes:loading',
    () => ({})
  )

  const canReadNotes = computed(() => can(PERMISSIONS.clinicalNotes.read))
  const currentRevision = computed(() => notesIndicator.revision?.value ?? 0)

  function getCached(appointmentId: string | null | undefined): ClinicalNote[] | undefined {
    if (!appointmentId) return undefined
    const entry = cache.value[appointmentId]
    if (!entry || entry.revision !== currentRevision.value) return undefined
    return entry.notes
  }

  function isLoading(appointmentId: string | null | undefined): boolean {
    if (!appointmentId) return false
    return loadingIds.value[appointmentId] === true
  }

  async function fetchIfNeeded(
    appointmentId: string,
    hasNotesIndicator: boolean
  ): Promise<ClinicalNote[]> {
    if (!appointmentId || !hasNotesIndicator || !canReadNotes.value) {
      return []
    }

    const revision = currentRevision.value

    const existing = getCached(appointmentId)
    if (existing) return existing

    const pending = inFlightRequests.get(appointmentId)
    if (pending?.request && pending.revision === revision) return pending.request

    // Registered before the request starts so a newer fetch (after a
    // revision bump) owns the slot and an older one finishing late does
    // not clear its loading flag.
    const entry: InFlight = { revision }
    inFlightRequests.set(appointmentId, entry)
    loadingIds.value = { ...loadingIds.value, [appointmentId]: true }

    const request = (async () => {
      try {
        const qs = new URLSearchParams({
          owner_type: 'appointment',
          owner_id: appointmentId
        })
        const response = await api.get<ApiResponse<ClinicalNote[]>>(
          `/api/v1/clinical_notes/notes?${qs.toString()}`,
          { errorToast: false }
        )
        const notes = Array.isArray(response.data) ? response.data : []
        if (inFlightRequests.get(appointmentId) === entry) {
          cache.value = { ...cache.value, [appointmentId]: { revision, notes } }
        }
        return notes
      } catch {
        return []
      } finally {
        if (inFlightRequests.get(appointmentId) === entry) {
          inFlightRequests.delete(appointmentId)
          const { [appointmentId]: _removed, ...rest } = loadingIds.value
          loadingIds.value = rest
        }
      }
    })()

    entry.request = request
    return request
  }

  function clearCache(): void {
    inFlightRequests.clear()
    cache.value = {}
    loadingIds.value = {}
  }

  return {
    canReadNotes,
    getCached,
    isLoading,
    fetchIfNeeded,
    clearCache
  }
}
