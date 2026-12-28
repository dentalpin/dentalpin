import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import BudgetPaymentsCard from '../../module_layers/payments/frontend/components/BudgetPaymentsCard.vue'
import BudgetCollectModal from '../../module_layers/payments/frontend/components/BudgetCollectModal.vue'

// The card computes pending as total - collected. In floats 120.3 - 100.1 is
// 20.200000000000003: Collect must prefill 20.2 and treat a typed 20.2 as
// settling the quote, not "pending after 0,00 €" (#1905).

mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useApi', () => () => ({
  get: vi.fn(async () => ({ data: [] })),
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  del: vi.fn()
}))

let allocations: Array<{ amount: string, refunded: string }> = []

beforeEach(() => {
  // Layer composables are not auto-imports in CI (no module layers).
  vi.stubGlobal('usePayments', () => ({
    fetchBudgetAllocations: async () => allocations.map((a, i) => ({
      id: `a${i}`, method: 'cash', created_at: new Date().toISOString(), ...a
    })),
    create: vi.fn()
  }))
})

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

async function openCollect(total: string, collected: string[]) {
  allocations = collected.map(amount => ({ amount, refunded: '0.00' }))
  const wrapper = await mountSuspended(BudgetPaymentsCard, {
    props: {
      ctx: { budget: { id: 'b1', patient_id: 'p1', budget_number: 'P-1', total, status: 'accepted' } }
    },
    global: { components: { BudgetCollectModal } },
    attachTo: document.body
  })
  await flushPromises()
  return wrapper
}

describe('Budget collect pending amount in cents (#1905)', () => {
  it.each([
    ['120.30', ['100.10'], 20.2],
    ['1.15', ['1.00'], 0.15],
    ['75.40', ['50.20', '5.10'], 20.1]
  ])('total %s, collected %j: prefill and settle at %s', async (total, collected, expected) => {
    const wrapper = await openCollect(total, collected)
    const modal = wrapper.findComponent(BudgetCollectModal)
    expect(modal.props('pendingAmount')).toBe(expected)

    const collect = wrapper.findAll('button').find(b => b.text().includes('payments.budgetCard.collect'))
    expect(collect).toBeDefined()
    await collect!.trigger('click')
    await flushPromises()
    const input = document.body.querySelector<HTMLInputElement>('input[type="number"]')
    expect(input).not.toBeNull()
    expect(input!.value).toBe(String(expected))

    // Typing the amount shown as pending settles the quote.
    input!.value = String(expected)
    input!.dispatchEvent(new Event('input'))
    await flushPromises()
    const text = document.body.textContent ?? ''
    expect(text).toContain('payments.budgetCollect.noteFullySettled')
    expect(text).not.toContain('payments.budgetCollect.notePendingAfter')
    expect(text).not.toContain('payments.budgetCollect.noteExcessToOnAccount')
  })

  it('compares in cents when the host passes an unrounded pending amount', async () => {
    await mountSuspended(BudgetCollectModal, {
      props: { open: false, budgetId: 'b1', patientId: 'p1', pendingAmount: 120.3 - 100.1 },
      attachTo: document.body
    }).then(w => w.setProps({ open: true }))
    await flushPromises()
    const input = document.body.querySelector<HTMLInputElement>('input[type="number"]')
    expect(input!.value).toBe('20.2')
    input!.value = '20.2'
    input!.dispatchEvent(new Event('input'))
    await flushPromises()
    expect(document.body.textContent).toContain('payments.budgetCollect.noteFullySettled')
  })
})
