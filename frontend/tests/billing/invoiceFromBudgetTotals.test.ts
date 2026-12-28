import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import FromBudget from '#module-layers/billing/frontend/pages/invoices/from-budget/[budgetId].vue'

const { budget } = vi.hoisted(() => ({ budget: { value: {} as Record<string, unknown> } }))
mockNuxtImport('useApi', () => () => ({
  get: async () => ({ data: [] }),
  post: async () => ({ data: { summaries: {} } })
}))
mockNuxtImport('useClinic', () => () => ({
  currentClinic: ref({ id: 'clinic-1' }),
  defaultPaymentTermDays: ref(30)
}))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('useCurrency', () => () => ({ format: (n: number) => `€${Number(n).toFixed(2)}` }))
mockNuxtImport('useRoute', () => () => ({ params: { budgetId: 'b1' }, query: {}, fullPath: '/invoices/from-budget/b1' }))
// Layer composables: not auto-imported when CI runs without the module layers.
vi.stubGlobal('useInvoices', () => ({ createFromBudget: vi.fn() }))
vi.stubGlobal('useBudgets', () => ({ fetchBudget: async () => budget.value }))
afterAll(() => vi.unstubAllGlobals())

// Decimals arrive as strings from the API.
function item(id: string, extra: Record<string, unknown> = {}) {
  return {
    id,
    unit_price: '12.50',
    quantity: 1,
    invoiced_quantity: 0,
    vat_rate: 21,
    line_discount: '0.00',
    global_discount_share: '0.00',
    ...extra
  }
}

describe('Invoice from quote preview totals', () => {
  let wrapper: VueWrapper | undefined
  afterEach(() => wrapper?.unmount())

  async function mount(items: unknown[], quantities: Record<string, number> = {}) {
    budget.value = { id: 'b1', budget_number: 'PRES-1', items }
    wrapper = await mountSuspended(FromBudget)
    await flushPromises()
    const vm = wrapper.vm as unknown as { updateQuantity: (id: string, qty: number) => void }
    Object.entries(quantities).forEach(([id, qty]) => vm.updateQuantity(id, qty))
    await nextTick()
    return wrapper.text()
  }

  it('rounds each line to cents and sums the rounded lines, like the invoice it creates', async () => {
    // Four 12.50 lines at 21 %: 2.625 VAT each, stored as 2.63 -> the invoice
    // is created with VAT 10.52 and a total of 60.52 (unrounded sum: 60.50).
    const text = await mount(['i1', 'i2', 'i3', 'i4'].map(id => item(id)))
    expect(text).toContain('€50.00')
    expect(text).toContain('€10.52')
    expect(text).toContain('€60.52')
    expect(text).not.toContain('€60.50')
  })

  it('bills the prorated quote discount in cents before VAT', async () => {
    // 3 x 10.00 at 21 % with a 1.00 global-discount share, one unit invoiced:
    // the backend bills 0.33 off, VAT 2.03 on 9.67, line total 11.70.
    const text = await mount([
      item('i1', { unit_price: '10.00', quantity: 3, global_discount_share: '1.00' }),
      item('i2', { discount_type: 'percentage', discount_value: '10.00', line_discount: '1.25' })
    ], { i1: 1 })
    // Line 2: 12.50 - 10 % = 11.25, VAT 2.36, total 13.61.
    expect(text).toContain('-€0.33')
    expect(text).toContain('€11.70')
    expect(text).toContain('€13.61')
    // Summary: subtotal 22.50, discount 1.58, VAT 4.39, total 25.31.
    expect(text).toContain('€22.50')
    expect(text).toContain('-€1.58')
    expect(text).toContain('€4.39')
    expect(text).toContain('€25.31')
  })
})
