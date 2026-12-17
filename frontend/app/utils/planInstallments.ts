export const MIN_ADD_INSTALLMENTS = 2
export const MAX_INSTALLMENTS = 120
export const DEFAULT_RECURRING_INSTALLMENTS = 12

export type InstallmentsErrorKey = 'invalidInteger' | 'outOfRange' | 'belowCompleted'

export interface InstallmentsValidation {
  valid: boolean
  value: number | null
  errorKey: InstallmentsErrorKey | null
}

/**
 * Parse and validate an optional instalments field in the add-item flow.
 * Empty input is valid and yields ``value: null`` (preserves single-session behaviour).
 * Non-empty values must be integers between 2 and 120.
 */
export function parseAddInstallments(
  raw: string | number | null | undefined
): InstallmentsValidation {
  if (raw === null || raw === undefined || String(raw).trim() === '') {
    return { valid: true, value: null, errorKey: null }
  }
  const num = Number(raw)
  if (!Number.isFinite(num) || !Number.isInteger(num)) {
    return { valid: false, value: null, errorKey: 'invalidInteger' }
  }
  if (num < MIN_ADD_INSTALLMENTS || num > MAX_INSTALLMENTS) {
    return { valid: false, value: null, errorKey: 'outOfRange' }
  }
  return { valid: true, value: num, errorKey: null }
}

/**
 * Parse and validate a target instalments count when editing an existing plan item.
 * Must be an integer between ``Math.max(1, completedCount)`` and 120.
 */
export function parseChangeInstallments(
  raw: string | number | null | undefined,
  completedCount: number
): InstallmentsValidation {
  if (raw === null || raw === undefined || String(raw).trim() === '') {
    return { valid: false, value: null, errorKey: 'invalidInteger' }
  }
  const num = Number(raw)
  if (!Number.isFinite(num) || !Number.isInteger(num)) {
    return { valid: false, value: null, errorKey: 'invalidInteger' }
  }
  if (num < completedCount) {
    return { valid: false, value: null, errorKey: 'belowCompleted' }
  }
  if (num < 1 || num > MAX_INSTALLMENTS) {
    return { valid: false, value: null, errorKey: 'outOfRange' }
  }
  return { valid: true, value: num, errorKey: null }
}

/**
 * Build localized session labels ("Cuota 1/18", "Instalment 1/18", ...) for N instalments.
 */
export function buildInstallmentLabels(
  count: number,
  t: (key: string, params?: Record<string, unknown>) => string
): string[] {
  return Array.from({ length: count }, (_, idx) =>
    t('clinical.plans.instalments.sessionLabel', { n: idx + 1, total: count })
  )
}
