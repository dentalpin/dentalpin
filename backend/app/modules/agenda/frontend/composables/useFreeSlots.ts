/**
 * Compute mobile-agenda timeline entries (busy / free / blocked) for a
 * single resource (professional or cabinet) on a given day.
 *
 * Pure client-side: subtracts existing appointments + availability
 * blocked ranges from the day window. Issue #61 / #1692.
 */
import type { Appointment } from '~~/app/types'
import type { AvailabilityPayload } from './useScheduleAvailability'
import { clinicNow, parseWallClock } from '~~/app/utils/wallClock'

export type ResourceKind = 'professional' | 'cabinet'

export interface ResourceRef {
  kind: ResourceKind
  id: string
}

export interface FreeSlotEntry {
  type: 'free'
  start: Date
  end: Date
  durationMin: number
  qualifies: boolean
}

export interface BusyEntry {
  type: 'busy'
  start: Date
  end: Date
  appointment: Appointment
}

export interface BlockedEntry {
  type: 'blocked'
  start: Date
  end: Date
  reason: 'clinic_closed' | 'professional_off' | 'on_break'
}

export type TimelineEntry = FreeSlotEntry | BusyEntry | BlockedEntry

export interface DaySummary {
  totalFreeMin: number
  nextFreeStart: Date | null
  nextFreeDurationMin: number | null
  qualifyingGapsCount: number
}

export interface DayBounds {
  startHour: number
  endHour: number
}

export interface NextFreeSlotMatch {
  date: Date
  slot: FreeSlotEntry
}

export const DEFAULT_DAY_BOUNDS: DayBounds = { startHour: 8, endHour: 21 }

interface Interval {
  start: Date
  end: Date
}

function isSameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear()
    && a.getMonth() === b.getMonth()
    && a.getDate() === b.getDate()
}

function localDateKey(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function dayWindow(date: Date, bounds: DayBounds): Interval {
  const start = new Date(date)
  start.setHours(bounds.startHour, 0, 0, 0)
  const end = new Date(date)
  if (bounds.endHour >= 24) {
    end.setHours(23, 59, 59, 999)
  } else {
    end.setHours(bounds.endHour, 0, 0, 0)
  }
  return { start, end }
}

function clamp(interval: Interval, window: Interval): Interval | null {
  const start = interval.start < window.start ? window.start : interval.start
  const end = interval.end > window.end ? window.end : interval.end
  if (end <= start) return null
  return { start, end }
}

function mergeIntervals(intervals: Interval[]): Interval[] {
  if (intervals.length === 0) return []
  const sorted = [...intervals].sort((a, b) => a.start.getTime() - b.start.getTime())
  const merged: Interval[] = []
  let cur = { start: new Date(sorted[0]!.start), end: new Date(sorted[0]!.end) }
  for (let i = 1; i < sorted.length; i++) {
    const next = sorted[i]!
    if (next.start.getTime() <= cur.end.getTime()) {
      if (next.end.getTime() > cur.end.getTime()) cur.end = new Date(next.end)
    } else {
      merged.push(cur)
      cur = { start: new Date(next.start), end: new Date(next.end) }
    }
  }
  merged.push(cur)
  return merged
}

function complement(window: Interval, busy: Interval[]): Interval[] {
  const free: Interval[] = []
  let cursor = window.start.getTime()
  for (const b of busy) {
    if (b.start.getTime() > cursor) {
      free.push({ start: new Date(cursor), end: new Date(b.start) })
    }
    cursor = Math.max(cursor, b.end.getTime())
  }
  if (cursor < window.end.getTime()) {
    free.push({ start: new Date(cursor), end: new Date(window.end) })
  }
  return free
}

function durationMinutes(interval: Interval): number {
  return Math.round((interval.end.getTime() - interval.start.getTime()) / 60000)
}

/**
 * Derive visible day bounds from open availability ranges, falling back
 * to `DEFAULT_DAY_BOUNDS` (08:00–21:00) when no open ranges exist.
 */
export function computeDayBounds(
  availability: AvailabilityPayload | null,
  fallback: DayBounds = DEFAULT_DAY_BOUNDS
): DayBounds {
  if (!availability) return fallback
  const open = availability.ranges.filter(r => r.state === 'open')
  if (open.length === 0) return fallback
  let minHour = 24
  let maxHour = 0
  for (const r of open) {
    const s = parseWallClock(r.start)
    const e = parseWallClock(r.end)
    minHour = Math.min(minHour, s.getHours())
    const eh = e.getMinutes() > 0 || e.getSeconds() > 0 ? e.getHours() + 1 : e.getHours()
    maxHour = Math.max(maxHour, eh)
  }
  minHour = Math.max(0, Math.min(minHour, 23))
  maxHour = Math.max(minHour + 1, Math.min(maxHour, 24))
  return { startHour: minHour, endHour: maxHour }
}

/**
 * Pure day computation shared by `useFreeSlots` and the 60-day slot finder.
 */
export function computeDayTimeline(opts: {
  appointments: readonly Appointment[]
  availability: AvailabilityPayload | null
  resource: ResourceRef | null
  date: Date
  minDurationMin: number
  bounds: DayBounds
}): {
  resourceAppointments: Appointment[]
  blockedRanges: BlockedEntry[]
  freeIntervals: FreeSlotEntry[]
  entries: TimelineEntry[]
} {
  const { appointments, availability, resource, date, minDurationMin, bounds } = opts
  const window_ = dayWindow(date, bounds)

  const resourceAppointments = !resource
    ? []
    : appointments.filter((apt) => {
        if (apt.status === 'cancelled') return false
        const start = parseWallClock(apt.start_time)
        if (!isSameDay(start, date)) return false
        if (resource.kind === 'professional') return apt.professional_id === resource.id
        return apt.cabinet === resource.id
      })

  const blockedRanges: BlockedEntry[] = []
  if (availability) {
    for (const r of availability.ranges) {
      if (r.state === 'open') continue
      if (resource?.kind === 'cabinet' && r.state === 'professional_off') continue
      if (resource?.kind === 'professional' && r.state === 'professional_off') {
        if (r.professional_id && r.professional_id !== resource.id) continue
      }
      const clamped = clamp(
        { start: parseWallClock(r.start), end: parseWallClock(r.end) },
        window_
      )
      if (!clamped) continue
      const reason: BlockedEntry['reason']
        = r.state === 'clinic_closed' ? 'clinic_closed' : 'professional_off'
      blockedRanges.push({ type: 'blocked', start: clamped.start, end: clamped.end, reason })
    }
  }

  const busyIntervals: Interval[] = []
  for (const apt of resourceAppointments) {
    const clamped = clamp(
      { start: parseWallClock(apt.start_time), end: parseWallClock(apt.end_time) },
      window_
    )
    if (clamped) busyIntervals.push(clamped)
  }
  for (const b of blockedRanges) {
    busyIntervals.push({ start: b.start, end: b.end })
  }
  const busyMerged = mergeIntervals(busyIntervals)

  const freeIntervals: FreeSlotEntry[] = complement(window_, busyMerged).map((iv) => {
    const dur = durationMinutes(iv)
    return {
      type: 'free' as const,
      start: iv.start,
      end: iv.end,
      durationMin: dur,
      qualifies: dur >= minDurationMin
    }
  })

  const entries: TimelineEntry[] = []
  for (const apt of resourceAppointments) {
    entries.push({
      type: 'busy',
      start: parseWallClock(apt.start_time),
      end: parseWallClock(apt.end_time),
      appointment: apt
    })
  }
  for (const b of blockedRanges) entries.push(b)
  for (const f of freeIntervals) {
    if (f.durationMin > 0) entries.push(f)
  }
  entries.sort((a, b) => a.start.getTime() - b.start.getTime())

  return { resourceAppointments, blockedRanges, freeIntervals, entries }
}

/**
 * Find the earliest free slot `>= minDurationMin` at or after `now` within
 * `[startDate, startDate + days - 1]` using the exact same day free-slot
 * logic as the mobile day view.
 */
export function findNextFreeSlotInRange(opts: {
  appointments: readonly Appointment[]
  availability: AvailabilityPayload | null
  resource: ResourceRef
  startDate: Date
  days: number
  minDurationMin: number
  now: Date
}): NextFreeSlotMatch | null {
  const { appointments, availability, resource, startDate, days, minDurationMin, now } = opts
  // Round `now` up to the next whole minute so we never suggest a minute already elapsed.
  const floorNow = new Date(now)
  if (floorNow.getSeconds() > 0 || floorNow.getMilliseconds() > 0) {
    floorNow.setMinutes(floorNow.getMinutes() + 1, 0, 0)
  } else {
    floorNow.setSeconds(0, 0)
  }

  for (let offset = 0; offset < days; offset++) {
    const day = new Date(startDate)
    day.setHours(0, 0, 0, 0)
    day.setDate(day.getDate() + offset)

    const key = localDateKey(day)
    const dayAvailability: AvailabilityPayload | null = availability
      ? { ...availability, ranges: availability.ranges.filter(r => r.start.slice(0, 10) === key) }
      : null

    const bounds = computeDayBounds(dayAvailability)
    const { freeIntervals } = computeDayTimeline({
      appointments,
      availability: dayAvailability,
      resource,
      date: day,
      minDurationMin,
      bounds
    })

    for (const gap of freeIntervals) {
      if (gap.end.getTime() <= floorNow.getTime()) continue
      const effectiveStart = gap.start.getTime() < floorNow.getTime() ? new Date(floorNow) : gap.start
      const effectiveDur = durationMinutes({ start: effectiveStart, end: gap.end })
      if (effectiveDur >= minDurationMin) {
        return {
          date: day,
          slot: {
            type: 'free',
            start: effectiveStart,
            end: gap.end,
            durationMin: effectiveDur,
            qualifies: true
          }
        }
      }
    }
  }

  return null
}

export function useFreeSlots(opts: {
  appointments: Ref<readonly Appointment[]> | ComputedRef<readonly Appointment[]>
  availability: Ref<AvailabilityPayload | null>
  resource: Ref<ResourceRef | null>
  date: Ref<Date>
  minDurationMin: Ref<number>
  bounds: Ref<DayBounds>
}) {
  const { appointments, availability, resource, date, minDurationMin, bounds } = opts

  const computedDay = computed(() => computeDayTimeline({
    appointments: appointments.value,
    availability: availability.value,
    resource: resource.value,
    date: date.value,
    minDurationMin: minDurationMin.value,
    bounds: bounds.value
  }))

  const freeIntervals = computed<FreeSlotEntry[]>(() => computedDay.value.freeIntervals)
  const entries = computed<TimelineEntry[]>(() => computedDay.value.entries)

  const summary = computed<DaySummary>(() => {
    const slots = freeIntervals.value
    // Slots are clinic wall-clock, so compare against the clinic's clock.
    const now = clinicNow(availability.value?.timezone)
    let totalFreeMin = 0
    let qualifyingGapsCount = 0
    let nextFreeStart: Date | null = null
    let nextFreeDurationMin: number | null = null
    for (const s of slots) {
      if (!s.qualifies) continue
      totalFreeMin += s.durationMin
      qualifyingGapsCount += 1
      if (s.end.getTime() <= now.getTime()) continue
      if (nextFreeStart === null || s.start.getTime() < nextFreeStart.getTime()) {
        nextFreeStart = s.start
        nextFreeDurationMin = s.durationMin
      }
    }
    // If no future qualifying slot but the day is in the future, surface
    // the first qualifying one regardless of clock.
    if (nextFreeStart === null && slots.length > 0 && !isSameDay(date.value, now)) {
      const first = slots.find(s => s.qualifies)
      if (first) {
        nextFreeStart = first.start
        nextFreeDurationMin = first.durationMin
      }
    }
    return { totalFreeMin, nextFreeStart, nextFreeDurationMin, qualifyingGapsCount }
  })

  return { entries, summary, freeIntervals }
}

/**
 * Format a duration in minutes as Spanish/English-friendly short label.
 * Examples: 30 -> "30 min", 75 -> "1 h 15 min", 60 -> "1 h".
 */
export function formatDuration(min: number): string {
  if (min < 60) return `${min} min`
  const h = Math.floor(min / 60)
  const m = min % 60
  if (m === 0) return `${h} h`
  return `${h} h ${m} min`
}
