import { describe, expect, it } from 'vitest'
import {
  COLLECTABLE_BUDGET_STATUSES,
  isBudgetAwaitingAcceptance,
  isBudgetCollectable
} from '#module-layers/payments/frontend/utils/budgetCollectable'

describe('budgetCollectable (D1)', () => {
  it('allows collecting only on accepted and completed quotes', () => {
    expect(COLLECTABLE_BUDGET_STATUSES).toEqual(['accepted', 'completed'])
    expect(isBudgetCollectable('accepted')).toBe(true)
    expect(isBudgetCollectable('completed')).toBe(true)
    expect(isBudgetCollectable('draft')).toBe(false)
    expect(isBudgetCollectable('sent')).toBe(false)
    expect(isBudgetCollectable('cancelled')).toBe(false)
    expect(isBudgetCollectable('rejected')).toBe(false)
    expect(isBudgetCollectable('expired')).toBe(false)
  })

  it('shows awaiting-acceptance hint only for draft and sent quotes', () => {
    expect(isBudgetAwaitingAcceptance('draft')).toBe(true)
    expect(isBudgetAwaitingAcceptance('sent')).toBe(true)
    expect(isBudgetAwaitingAcceptance('accepted')).toBe(false)
    expect(isBudgetAwaitingAcceptance('completed')).toBe(false)
    expect(isBudgetAwaitingAcceptance('cancelled')).toBe(false)
    expect(isBudgetAwaitingAcceptance('rejected')).toBe(false)
    expect(isBudgetAwaitingAcceptance('expired')).toBe(false)
  })
})
