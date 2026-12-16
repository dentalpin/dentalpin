import type { Appointment } from '~~/app/types'

export const SLOT_MINUTES = 15
export const SLOTS_PER_HOUR = 60 / SLOT_MINUTES
export const AGENDA_GUTTER_WIDTH = 68

/**
 * Label shown in the time gutter for a 15-minute row.
 * Full hours render as `HH:00`, quarters as `:15` / `:30` / `:45`.
 * When the row is hovered, always show the full `HH:MM` so the exact
 * time of a quarter slot is immediately clear.
 */
export function formatGutterLabel(slot: string, slotIndex: number, isHovered: boolean): string {
  if (isHovered || slotIndex % SLOTS_PER_HOUR === 0) return slot
  return slot.slice(2)
}

/**
 * Horizontal divider classes for a 15-minute grid row.
 * - Full hour (`:00`): prominent solid line
 * - Half hour (`:30`): lighter dashed line
 * - Quarters (`:15`, `:45`): faint subtle line
 */
export function getSlotRowBorderClass(slotIndex: number): string {
  if (slotIndex === 0) return 'border-t-0'
  const mod = slotIndex % SLOTS_PER_HOUR
  if (mod === 0) return 'border-t border-solid border-[var(--color-border)]'
  if (mod === 2) return 'border-t border-dashed border-[var(--color-border)]/70'
  return 'border-t border-solid border-[var(--color-border-subtle)]/55'
}

/**
 * Clinic wall-clock `HH:MM` extracted directly from an ISO timestamp
 * (never via `new Date(iso).getHours()`, which shifts into device TZ).
 */
export function appointmentClockTime(iso: string): string {
  return iso.split('T')[1]?.substring(0, 5) ?? '00:00'
}

/**
 * Format a wall-clock time range (`10:15–11:00`).
 */
export function formatTimeRange(startTime: string, endTime: string): string {
  return `${startTime}–${endTime}`
}

/**
 * Decide whether an appointment block is too short or narrow for full
 * multi-line content (show start time + patient surname only when compact).
 */
export function isCompactAppointmentCard(heightPx: number, widthPx: number): boolean {
  return heightPx < 36 || widthPx < 110
}

/**
 * Patient label for a calendar card: surname only in compact mode,
 * full name when there is room.
 */
export function appointmentPatientLabel(
  appointment: Appointment,
  compact: boolean,
  noPatientLabel: string
): string {
  const patient = appointment.patient
  if (!patient) return noPatientLabel
  if (compact) {
    return patient.last_name?.trim() || patient.first_name?.trim() || noPatientLabel
  }
  return `${patient.first_name} ${patient.last_name}`.trim() || noPatientLabel
}
