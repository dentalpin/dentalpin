import type { Appointment } from '~~/app/types'
import type { BlockedSegment } from '../composables/useBlockedSegments'
import type { CalendarBounds } from '../composables/useCalendarBounds'

const WALL_CLOCK_RE = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})/

// Reads the wall clock as the grid does (the ISO string's own digits);
// a malformed value is skipped rather than breaking the whole view.
function wallClock(iso: string): { date: string, hour: number, minute: number } | null {
  const m = WALL_CLOCK_RE.exec(iso)
  return m ? { date: m[1]!, hour: Number(m[2]), minute: Number(m[3]) } : null
}

/**
 * Widen the open-hours bounds so every appointment on screen gets a row.
 * The editor lets staff book outside opening hours on purpose, and the
 * grid positions an appointment from ``startHour`` without clamping, so
 * an 08:00 visit in a 09:00 grid was drawn above the first row and a
 * 19:00 one below the last (#1644). Rows are whole hours: the start is
 * rounded down, the end up. Hours are the wall clock of the ISO string,
 * as the grid reads them.
 */
export function boundsCoveringAppointments(
  bounds: CalendarBounds,
  appointments: Array<Pick<Appointment, 'start_time' | 'end_time'>>
): CalendarBounds {
  let { startHour, endHour } = bounds
  for (const apt of appointments) {
    const s = wallClock(apt.start_time)
    const e = wallClock(apt.end_time)
    if (!s || !e) continue
    startHour = Math.min(startHour, s.hour)
    // Ending on a later day (at midnight) fills the day to its end.
    const end = e.date === s.date ? (e.minute > 0 ? e.hour + 1 : e.hour) : 24
    endHour = Math.max(endHour, end)
  }
  startHour = Math.max(0, startHour)
  endHour = Math.max(startHour + 1, Math.min(endHour, 24))
  return { startHour, endHour }
}

/**
 * Blocked segments are computed on a whole-day grid (slot 0 = 00:00) so
 * they stay correct when the visible bounds change; this shifts them
 * onto the visible grid and clips what falls outside.
 */
export function segmentsOnGrid(
  segments: BlockedSegment[],
  bounds: CalendarBounds,
  slotsPerHour: number
): BlockedSegment[] {
  const offset = bounds.startHour * slotsPerHour
  const maxSlot = (bounds.endHour - bounds.startHour) * slotsPerHour
  const out: BlockedSegment[] = []
  for (const seg of segments) {
    const startSlot = Math.max(0, seg.startSlot - offset)
    const endSlot = Math.min(maxSlot, seg.endSlot - offset)
    if (endSlot > startSlot) out.push({ ...seg, startSlot, endSlot })
  }
  return out
}
