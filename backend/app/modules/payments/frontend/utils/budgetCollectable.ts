/**
 * Quote statuses from which staff may record a payment directly on the quote card.
 *
 * Assumption (D1): collecting on a draft or unaccepted ("sent") quote is hidden so
 * money is not held on quotes that cannot be invoiced yet. If the clinic decides to
 * allow deposits on sent quotes, add `'sent'` to this list.
 */
export const COLLECTABLE_BUDGET_STATUSES = ['accepted', 'completed'] as const

const TERMINAL_BUDGET_STATUSES = new Set(['cancelled', 'rejected', 'expired'])

export function isBudgetCollectable(status?: string | null): boolean {
  if (!status) return false
  return (COLLECTABLE_BUDGET_STATUSES as readonly string[]).includes(status)
}

export function isBudgetAwaitingAcceptance(status?: string | null): boolean {
  if (!status) return false
  return !isBudgetCollectable(status) && !TERMINAL_BUDGET_STATUSES.has(status)
}
