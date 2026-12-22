import type { ApiResponse } from '~~/app/types'

export interface ProfessionalVisit {
  id: string
  clinic_id: string
  user_id: string
  visit_date: string
  start_time: string | null
  end_time: string | null
  note: string | null
  created_at: string
  updated_at: string
}

export interface ProfessionalAppointmentDay {
  professional_id: string
  date: string
  count: number
}

export interface ProfessionalVisitBatchPayload {
  user_id: string
  add_dates: string[]
  remove_dates: string[]
  start_time?: string | null
  end_time?: string | null
  note?: string | null
}

export interface VisitProfessionalLike {
  id: string
  first_name?: string | null
  last_name?: string | null
  color: string
}

export interface VisitBadge {
  id: string
  userId: string
  name: string
  color: string
  textColor: '#0f172a' | '#ffffff'
  times: string | null
  note: string | null
  visitDate: string
}

function parseHexRgb(hexColor: string): [number, number, number] | null {
  const cleaned = hexColor.trim().replace(/^#/, '')
  if (/^[0-9a-fA-F]{3}$/.test(cleaned)) {
    const r = Number.parseInt(cleaned[0]! + cleaned[0]!, 16)
    const g = Number.parseInt(cleaned[1]! + cleaned[1]!, 16)
    const b = Number.parseInt(cleaned[2]! + cleaned[2]!, 16)
    return [r, g, b]
  }
  if (/^[0-9a-fA-F]{6}$/.test(cleaned)) {
    const r = Number.parseInt(cleaned.slice(0, 2), 16)
    const g = Number.parseInt(cleaned.slice(2, 4), 16)
    const b = Number.parseInt(cleaned.slice(4, 6), 16)
    return [r, g, b]
  }
  return null
}

function srgbToLinear(channel: number): number {
  const c = channel / 255
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
}

/**
 * Compute an accessible foreground text color (dark slate or white) for a
 * solid professional color badge using WCAG relative luminance.
 */
export function getContrastTextColor(hexColor: string): '#0f172a' | '#ffffff' {
  const rgb = parseHexRgb(hexColor)
  if (!rgb) return '#ffffff'
  const luminance = 0.2126 * srgbToLinear(rgb[0])
    + 0.7152 * srgbToLinear(rgb[1])
    + 0.0722 * srgbToLinear(rgb[2])
  const contrastWhite = (1.0 + 0.05) / (luminance + 0.05)
  return contrastWhite >= 3 ? '#ffffff' : '#0f172a'
}

export function formatVisitTimeRange(
  startTime?: string | null,
  endTime?: string | null
): string | null {
  if (!startTime || !endTime) return null
  return `${startTime.slice(0, 5)}–${endTime.slice(0, 5)}`
}

export function groupVisitsByDate(
  visits: ProfessionalVisit[],
  professionals: VisitProfessionalLike[]
): Record<string, VisitBadge[]> {
  const profById = new Map<string, VisitProfessionalLike>()
  for (const prof of professionals) {
    profById.set(prof.id, prof)
  }

  const grouped: Record<string, VisitBadge[]> = {}
  for (const visit of visits) {
    const prof = profById.get(visit.user_id)
    if (!prof) continue
    const name = `${prof.first_name ?? ''} ${prof.last_name ?? ''}`.trim()
    ;(grouped[visit.visit_date] ??= []).push({
      id: visit.id,
      userId: visit.user_id,
      name,
      color: prof.color,
      textColor: getContrastTextColor(prof.color),
      times: formatVisitTimeRange(visit.start_time, visit.end_time),
      note: visit.note ?? null,
      visitDate: visit.visit_date
    })
  }
  return grouped
}

export function useProfessionalVisits() {
  const api = useApi()

  async function fetchVisits(params: {
    start: string
    end: string
    professional_id?: string
  }): Promise<ProfessionalVisit[]> {
    const query = new URLSearchParams({
      start: params.start,
      end: params.end
    })
    if (params.professional_id) {
      query.set('professional_id', params.professional_id)
    }
    try {
      const response = await api.get<ApiResponse<ProfessionalVisit[]>>(
        `/api/v1/agenda/professional-visits?${query.toString()}`
      )
      return response.data ?? []
    } catch {
      // Informative layer: never break the agenda when the endpoint fails.
      return []
    }
  }

  async function fetchAppointmentDays(
    params: { start: string, end: string }
  ): Promise<ProfessionalAppointmentDay[]> {
    const query = new URLSearchParams(params)
    const response = await api.raw(
      `/api/v1/agenda/professional-appointment-days?${query.toString()}`,
      { signal: AbortSignal.timeout(10_000) }
    )
    if (!response.ok) throw new Error(`Appointment days request failed (${response.status})`)
    const payload: ApiResponse<ProfessionalAppointmentDay[]> = await response.json()
    return payload.data ?? []
  }

  async function batchUpdateVisits(
    payload: ProfessionalVisitBatchPayload
  ): Promise<ProfessionalVisit[]> {
    const response = await api.put<ApiResponse<ProfessionalVisit[]>>(
      '/api/v1/agenda/professional-visits',
      payload
    )
    return response.data ?? []
  }

  async function deleteVisit(visitId: string): Promise<void> {
    await api.del(`/api/v1/agenda/professional-visits/${visitId}`)
  }

  return {
    fetchVisits,
    fetchAppointmentDays,
    batchUpdateVisits,
    deleteVisit
  }
}
