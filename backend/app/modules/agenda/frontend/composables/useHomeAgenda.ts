import { clinicNow } from '~~/app/utils/wallClock'
import { formatLocalDate } from '../utils/date'
import { useScheduleAvailability } from './useScheduleAvailability'
import type { Appointment, PaginatedResponse } from '~~/app/types'

// One request per range in flight: the widgets mounting together on Home
// share it instead of each firing its own.
let todayInFlight: Promise<Appointment[]> | null = null
let tomorrowInFlight: Promise<Appointment[]> | null = null

/**
 * Shared state for agenda widgets on the home dashboard. Today's and
 * tomorrow's appointments are shared across the KPI tiles, timeline
 * strip and unconfirmed panel. Widgets refetch on every mount (the app
 * has no <KeepAlive>) and keep showing the cached rows meanwhile; the
 * `*Loaded` flags only drive the first-load skeleton.
 */
export function useHomeAgenda() {
  const api = useApi()
  const { currentClinic } = useClinicState()
  const { fetchOpenRanges } = useScheduleAvailability()
  const laterDay = useState<string>('agenda.home:later-day', () => '')

  const todayAppointments = useState<Appointment[]>('agenda.home:today', () => [])
  const tomorrowUnconfirmed = useState<Appointment[]>('agenda.home:tomorrow-unconfirmed', () => [])
  const todayLoaded = useState<boolean>('agenda.home:today-loaded', () => false)
  const tomorrowLoaded = useState<boolean>('agenda.home:tomorrow-loaded', () => false)

  /** The clinic's calendar day `offsetDays` from its today, as `YYYY-MM-DD`. */
  function clinicDay(offsetDays: number): string {
    const now = clinicNow(currentClinic.value?.timezone)
    return formatLocalDate(new Date(now.getFullYear(), now.getMonth(), now.getDate() + offsetDays))
  }

  /**
   * Whole-day bounds as naive wall-clock; the API reads them in the
   * clinic's zone, so the window is the clinic's day on every device.
   */
  function dayRange(day: string): { start: string, end: string } {
    return { start: day + 'T00:00:00', end: day + 'T23:59:59.999999' }
  }

  function fetchToday(): Promise<Appointment[]> {
    todayInFlight ??= loadToday().finally(() => {
      todayInFlight = null
    })
    return todayInFlight
  }

  function fetchTomorrowUnconfirmed(): Promise<Appointment[]> {
    tomorrowInFlight ??= loadTomorrowUnconfirmed().finally(() => {
      tomorrowInFlight = null
    })
    return tomorrowInFlight
  }

  async function loadToday(): Promise<Appointment[]> {
    const { start, end } = dayRange(clinicDay(0))
    try {
      const res = await api.get<PaginatedResponse<Appointment>>(
        `/api/v1/agenda/appointments?start_date=${start}&end_date=${end}&page_size=500`
      )
      todayAppointments.value = res.data
    } catch {
      todayAppointments.value = []
    } finally {
      todayLoaded.value = true
    }
    return todayAppointments.value
  }

  async function loadTomorrowUnconfirmed(): Promise<Appointment[]> {
    const tomorrow = clinicDay(1)
    const ranges = await fetchOpenRanges({ start: tomorrow, end: clinicDay(7) })
    const day = ranges?.[0]?.start.slice(0, 10) ?? tomorrow
    laterDay.value = day === tomorrow ? '' : day
    const { start, end } = dayRange(day)
    try {
      const res = await api.get<PaginatedResponse<Appointment>>(
        `/api/v1/agenda/appointments?start_date=${start}&end_date=${end}&status=scheduled&page_size=500`
      )
      tomorrowUnconfirmed.value = res.data
    } catch {
      tomorrowUnconfirmed.value = []
    } finally {
      tomorrowLoaded.value = true
    }
    return tomorrowUnconfirmed.value
  }

  function replaceTodayAppointment(updated: Appointment): void {
    todayAppointments.value = todayAppointments.value.map(a =>
      a.id === updated.id ? updated : a
    )
  }

  function removeTomorrowUnconfirmed(id: string): void {
    tomorrowUnconfirmed.value = tomorrowUnconfirmed.value.filter(a => a.id !== id)
  }

  return {
    // shallowReadonly (see useAppointments): the list cannot be swapped,
    // elements keep their `Appointment` type for child props.
    laterDay: readonly(laterDay),
    todayAppointments: shallowReadonly(todayAppointments),
    tomorrowUnconfirmed: shallowReadonly(tomorrowUnconfirmed),
    todayLoaded: readonly(todayLoaded),
    tomorrowLoaded: readonly(tomorrowLoaded),
    fetchToday,
    fetchTomorrowUnconfirmed,
    replaceTodayAppointment,
    removeTomorrowUnconfirmed
  }
}
