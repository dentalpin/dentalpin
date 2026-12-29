import { formatLocalDate } from './date'

/**
 * Pure date helpers for the agenda "jump to a date" control. Every Date
 * here is a *wall-clock calendar day* (local midnight), the same
 * convention the agenda views use for `currentDate` / `currentWeekStart`.
 */

export function startOfDay(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate())
}

/** Parse `YYYY-MM-DD` as a wall-clock calendar day (local midnight). */
export function dateFromKey(key: string): Date {
  const [y, m, d] = key.split('-').map(Number)
  return new Date(y!, (m ?? 1) - 1, d ?? 1)
}

export function addDays(date: Date, days: number): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days)
}

/** Monday of the week containing `date` (weeks start on Monday). */
export function mondayOf(date: Date): Date {
  const diff = (date.getDay() + 6) % 7
  return addDays(startOfDay(date), -diff)
}

/**
 * Add whole months and clamp to the last day of the target month, so
 * 31 Jan + 1 month is 28/29 Feb, never 3 Mar.
 */
export function addMonthsClamped(date: Date, months: number): Date {
  const first = new Date(date.getFullYear(), date.getMonth() + months, 1)
  const lastDay = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate()
  return new Date(first.getFullYear(), first.getMonth(), Math.min(date.getDate(), lastDay))
}

export type JumpShortcutId = 'in2Weeks' | 'in1Month' | 'in3Months' | 'in6Months'

export interface JumpShortcut {
  id: JumpShortcutId
  date: Date
}

/** Quick targets, always counted from `today` (the clinic's today). */
export function jumpShortcuts(today: Date): JumpShortcut[] {
  const base = startOfDay(today)
  return [
    { id: 'in2Weeks', date: addDays(base, 14) },
    { id: 'in1Month', date: addMonthsClamped(base, 1) },
    { id: 'in3Months', date: addMonthsClamped(base, 3) },
    { id: 'in6Months', date: addMonthsClamped(base, 6) }
  ]
}

export interface MonthCell {
  date: Date
  key: string
  inMonth: boolean
}

/**
 * Six Monday-first weeks (always 42 cells, so the panel never changes
 * height) covering `month` (0-based) of `year`.
 */
export function buildMonthGrid(year: number, month: number): MonthCell[] {
  const start = mondayOf(new Date(year, month, 1))
  return Array.from({ length: 42 }, (_, i) => {
    const date = addDays(start, i)
    return { date, key: formatLocalDate(date), inMonth: date.getMonth() === month }
  })
}

export function shiftMonth(year: number, month: number, delta: number): { year: number, month: number } {
  const d = new Date(year, month + delta, 1)
  return { year: d.getFullYear(), month: d.getMonth() }
}
