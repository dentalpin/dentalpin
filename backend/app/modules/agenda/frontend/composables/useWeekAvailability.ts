import type { AvailabilityPayload } from './useScheduleAvailability'
import { useScheduleAvailability } from './useScheduleAvailability'
import { formatLocalDate } from '../utils/date'

export interface AvailabilityChip { id: string, name: string, color: string, times: string }
interface ProfessionalLike { id: string, first_name?: string | null, last_name?: string | null, color: string }

export function useWeekAvailability() {
  const { fetch } = useScheduleAvailability()
  let cachedWeek = ''
  const cache = new Map<string, Promise<AvailabilityPayload | null>>()
  async function load(start: Date, professionals: ProfessionalLike[]) {
    const end = new Date(start)
    end.setDate(end.getDate() + 6)
    const week = formatLocalDate(start)
    if (week !== cachedWeek) {
      cachedWeek = week
      cache.clear()
    }
    const payloads = await Promise.all(professionals.map(async (professional) => {
      let pending = cache.get(professional.id)
      if (!pending) {
        pending = fetch({ start: week, end: formatLocalDate(end), professional_id: professional.id })
        cache.set(professional.id, pending)
      }
      return { professional, payload: await pending }
    }))
    const chips: Record<string, AvailabilityChip[]> = {}
    const byId: Record<string, AvailabilityPayload | null> = {}
    for (const { professional, payload } of payloads) {
      byId[professional.id] = payload
      const byDay: Record<string, string[]> = {}
      for (const range of payload?.ranges ?? []) {
        if (range.state !== 'open') continue
        const day = range.start.slice(0, 10)
        ;(byDay[day] ??= []).push(`${range.start.slice(11, 16)}–${range.end.slice(11, 16)}`)
      }
      for (const [day, times] of Object.entries(byDay)) {
        ;(chips[day] ??= []).push({ id: professional.id, name: `${professional.first_name ?? ''} ${professional.last_name ?? ''}`.trim(), color: professional.color, times: times.join(', ') })
      }
    }
    return { chips, byId }
  }
  return { load }
}
