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

export type UnitPriceErrorKey = 'invalidAmount'

export interface UnitPriceValidation {
  valid: boolean
  /** Normalised amount with two decimals ("80.00"), or null when the field is empty. */
  value: string | null
  errorKey: UnitPriceErrorKey | null
}

/**
 * Parse the optional price of each instalment typed by the user.
 * Empty input is valid and means "use the catalog price". Accepts a comma or a
 * dot as decimal separator, up to two decimals, and must be greater than zero.
 */
export function parseInstallmentUnitPrice(
  raw: string | number | null | undefined
): UnitPriceValidation {
  if (raw === null || raw === undefined || String(raw).trim() === '') {
    return { valid: true, value: null, errorKey: null }
  }
  const text = String(raw).trim().replace(',', '.')
  if (!/^\d{1,8}(\.\d{1,2})?$/.test(text) || Number(text) <= 0) {
    return { valid: false, value: null, errorKey: 'invalidAmount' }
  }
  return { valid: true, value: Number(text).toFixed(2), errorKey: null }
}

/**
 * The price to send as ``installment_unit_price``: only when the user may change
 * prices, the field holds a valid amount and it differs from the catalog price.
 */
export function installmentUnitPriceOverride(
  raw: string | number | null | undefined,
  catalogPrice: string | number | null | undefined,
  allowed: boolean
): string | null {
  if (!allowed) return null
  const parsed = parseInstallmentUnitPrice(raw)
  if (!parsed.valid || parsed.value === null) return null
  const base = catalogPrice === null || catalogPrice === undefined ? Number.NaN : Number(catalogPrice)
  if (Number.isFinite(base) && Math.abs(base - Number(parsed.value)) < 0.005) return null
  return parsed.value
}
