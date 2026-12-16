import type { ApiResponse, ClinicalNote } from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'

const inFlightRequests = new Map<string, Promise<ClinicalNote[]>>()

/**
 * Lazy, cached appointment notes loader for the agenda hover card.
 *
 * Calls the public `clinical_notes` HTTP endpoint directly (no cross-module
 * JS imports, preserving module isolation) and only fetches when the caller
 * confirms the appointment has notes via `useAppointmentNotesIndicator` AND
 * the user holds `clinical_notes.notes.read`.
 */
export function useAppointmentHoverNotes() {
  const api = useApi()
  const { can } = usePermissions()

  const cache = useState<Record<string, ClinicalNote[]>>(
    'agenda:hover-notes:cache',
    () => ({})
  )
  const loadingIds = useState<Record<string, true>>(
    'agenda:hover-notes:loading',
    () => ({})
  )

  const canReadNotes = computed(() => can(PERMISSIONS.clinicalNotes.read))

  function getCached(appointmentId: string | null | undefined): ClinicalNote[] | undefined {
    if (!appointmentId) return undefined
    return cache.value[appointmentId]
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

    const existing = cache.value[appointmentId]
    if (existing) return existing

    const pending = inFlightRequests.get(appointmentId)
    if (pending) return pending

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
        cache.value = { ...cache.value, [appointmentId]: notes }
        return notes
      } catch {
        return []
      } finally {
        inFlightRequests.delete(appointmentId)
        const { [appointmentId]: _removed, ...rest } = loadingIds.value
        loadingIds.value = rest
      }
    })()

    inFlightRequests.set(appointmentId, request)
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
