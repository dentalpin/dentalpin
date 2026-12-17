import type { Appointment, AppointmentStatus, Professional } from '~~/app/types'
import type { TimelineEntry } from '../composables/useFreeSlots'

/**
 * Compact professional label for the mobile resource picker button,
 * e.g. `"Elena Martín"` → `"Elena M."`.
 */
export function formatCompactProfessionalLabel(
  prof: Pick<Professional, 'first_name' | 'last_name'>
): string {
  const first = (prof.first_name ?? '').trim()
  const last = (prof.last_name ?? '').trim()
  if (!first) return last
  if (!last) return first
  const initial = Array.from(last)[0]?.toLocaleUpperCase()
  return initial ? `${first} ${initial}.` : first
}

/**
 * Sanitize a phone number for `tel:` links. Keeps an optional leading `+`
 * and ASCII digits; returns `null` when fewer than 3 digits remain.
 */
export function buildTelHref(phone: string | null | undefined): string | null {
  if (!phone) return null
  const trimmed = phone.trim()
  if (!trimmed) return null
  const hasPlus = trimmed.startsWith('+')
  const digits = trimmed.replace(/\D+/g, '')
  if (digits.length < 3) return null
  return `tel:${hasPlus ? '+' : ''}${digits}`
}

/**
 * Build a privacy-safe `https://wa.me/<digits>` link with NO prefilled
 * message or health data. Returns `null` when fewer than 7 digits remain.
 */
export function buildWhatsAppHref(phone: string | null | undefined): string | null {
  if (!phone) return null
  let digits = phone.replace(/\D+/g, '')
  if (digits.startsWith('00')) digits = digits.slice(2)
  if (digits.length < 7) return null
  return `https://wa.me/${digits}`
}

/**
 * Decide whether a touch gesture on the mobile timeline should change day.
 * Requires at least `threshold` px horizontal movement and a predominantly
 * horizontal angle (`|dx| > |dy| * 1.5`) so vertical scrolling is unaffected.
 */
export function evaluateSwipeGesture(
  dx: number,
  dy: number,
  threshold = 60
): 'prev' | 'next' | null {
  if (Math.abs(dx) < threshold) return null
  if (Math.abs(dx) <= Math.abs(dy) * 1.5) return null
  return dx < 0 ? 'next' : 'prev'
}

export interface NowIndicatorPosition {
  kind: 'before' | 'inside' | 'after'
  index: number
  /** Progress `[0, 1]` through `entries[index]` when `kind === 'inside'`. */
  fraction: number
}

/**
 * Locate where the clinic's current time falls inside a chronological list
 * of mobile timeline entries.
 */
export function findNowIndicatorPosition(
  entries: readonly TimelineEntry[],
  now: Date | null
): NowIndicatorPosition | null {
  if (!now || entries.length === 0) return null
  const nowMs = now.getTime()

  for (let i = 0; i < entries.length; i++) {
    const entry = entries[i]!
    const startMs = entry.start.getTime()
    const endMs = entry.end.getTime()

    if (nowMs < startMs) {
      return { kind: 'before', index: i, fraction: 0 }
    }
    if (nowMs <= endMs) {
      const span = Math.max(1, endMs - startMs)
      const fraction = Math.min(1, Math.max(0, (nowMs - startMs) / span))
      return { kind: 'inside', index: i, fraction }
    }
  }

  return { kind: 'after', index: entries.length - 1, fraction: 1 }
}

/**
 * Default `scheduled` status is omitted on compact mobile cards to reduce
 * visual noise; every other status is shown as a coloured icon + label.
 */
export function isExceptionalStatus(status: AppointmentStatus): boolean {
  return status !== 'scheduled'
}

/**
 * Single-line summary of the appointment's treatments or legacy reason.
 */
export function formatAppointmentTreatment(
  appointment: Appointment,
  locale: string
): string {
  if (appointment.treatments && appointment.treatments.length > 0) {
    const names = appointment.treatments
      .map(tr => tr.names?.[locale] || tr.names?.es || tr.names?.en || tr.internal_code)
      .filter(Boolean)
    if (names.length > 0) return names.join(', ')
  }
  return appointment.treatment_type?.trim() || ''
}

/**
 * Stable identifier for a free slot so a slot found by "Find a slot" can
 * be matched and highlighted in the day timeline.
 */
export function freeSlotKey(start: Date, end: Date): string {
  return `${start.getFullYear()}-${String(start.getMonth() + 1).padStart(2, '0')}-${String(start.getDate()).padStart(2, '0')}|${String(start.getHours()).padStart(2, '0')}:${String(start.getMinutes()).padStart(2, '0')}-${String(end.getHours()).padStart(2, '0')}:${String(end.getMinutes()).padStart(2, '0')}`
}
