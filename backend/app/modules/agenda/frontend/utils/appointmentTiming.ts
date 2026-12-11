import type { Appointment, AppointmentCreate } from '~~/app/types'

const MS_PER_MINUTE = 60_000

interface AppointmentTiming {
  date: string
  startTime: string
  duration: number
}

interface SavedAppointmentTiming extends AppointmentTiming {
  startIso: string
}

type AppointmentTimes = Pick<AppointmentCreate, 'start_time' | 'end_time'>

export function readAppointmentTiming(
  appointment: Pick<Appointment, 'start_time' | 'end_time'>
): SavedAppointmentTiming {
  return {
    date: appointment.start_time.slice(0, 10),
    startTime: appointment.start_time.slice(11, 16),
    duration: (Date.parse(appointment.end_time) - Date.parse(appointment.start_time)) / MS_PER_MINUTE,
    startIso: appointment.start_time
  }
}

export function appointmentTimes(timing: AppointmentTiming): AppointmentTimes {
  const startTime = `${timing.date}T${timing.startTime}:00`
  // Use UTC for the arithmetic, then send clinic-local wall-clock timestamps.
  const end = new Date(Date.parse(`${startTime}Z`) + timing.duration * MS_PER_MINUTE)
  return { start_time: startTime, end_time: end.toISOString().replace(/(?:\.000)?Z$/, '') }
}

export function editedAppointmentTimes(
  original: SavedAppointmentTiming,
  timing: AppointmentTiming
): Partial<AppointmentTimes> {
  if (timing.date !== original.date || timing.startTime !== original.startTime) {
    return appointmentTimes(timing)
  }
  if (timing.duration === original.duration) return {}

  // Keep the persisted start instant, including its offset and seconds.
  const end = new Date(Date.parse(original.startIso) + timing.duration * MS_PER_MINUTE)
  return { end_time: end.toISOString() }
}

/**
 * Whole minutes between an appointment's start and end. A drag-move keeps
 * this length; only a resize changes it (#1531).
 */
export function appointmentDurationMinutes(
  appointment: Pick<Appointment, 'start_time' | 'end_time'>
): number {
  return Math.round(readAppointmentTiming(appointment).duration)
}

/**
 * `HH:MM` plus `minutes`, on the same calendar day. Not wrapped at
 * midnight: the calendar grid ends at 24:00 at most.
 */
export function addMinutesToClockTime(time: string, minutes: number): string {
  const [hours = 0, mins = 0] = time.split(':').map(Number)
  const total = hours * 60 + mins + minutes
  const h = Math.floor(total / 60)
  const m = total % 60
  return `${h.toString().padStart(2, '0')}:${m.toString().padStart(2, '0')}`
}
