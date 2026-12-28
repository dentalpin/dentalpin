/**
 * Carry a report period between pages through `?date_from=&date_to=`
 * (the names /payments already reads), so a dashboard click opens the
 * detail page on the period the user was looking at.
 */
import type { LocationQuery } from 'vue-router'

export interface ReportPeriod {
  from: string
  to: string
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

/** Detail-page link that keeps the period. */
export function periodLink(path: string, period: ReportPeriod | null | undefined): string {
  if (!period?.from || !period?.to) return path
  const qs = new URLSearchParams({ date_from: period.from, date_to: period.to })
  return `${path}?${qs.toString()}`
}

/** The period a detail page was opened with, or null to keep its default. */
export function periodFromQuery(query: LocationQuery): ReportPeriod | null {
  const from = query.date_from
  const to = query.date_to
  if (typeof from !== 'string' || typeof to !== 'string') return null
  if (!ISO_DATE.test(from) || !ISO_DATE.test(to) || from > to) return null
  return { from, to }
}
