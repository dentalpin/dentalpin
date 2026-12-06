import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import BudgetsListPage from '#module-layers/budget/frontend/pages/budgets/index.vue'

const { get, query } = vi.hoisted(() => ({
  get: vi.fn(),
  query: { value: {} as Record<string, string> }
}))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn() }))
// Filters live in the URL: useListQuery parses them from the route query.
mockNuxtImport('useRoute', () => () => ({ query: query.value, fullPath: '/budgets' }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('usePermissions', () => () => ({ can: () => false }))
// useBudgets lives in the budget layer (not auto-imported when CI runs without layers).
vi.stubGlobal('useBudgets', () => ({ downloadPDF: vi.fn(), deleteBudget: vi.fn() }))

const FILTER_URL = '/api/v1/payments/filters/budgets-by-status'

describe('Budget list payment filter scope (#1487)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    get.mockImplementation(async (url: string) => {
      if (url.startsWith(FILTER_URL)) return { data: { budget_ids: ['b-1'], truncated: false } }
      return { data: [], total: 0 }
    })
  })
  afterEach(() => wrapper?.unmount())

  async function filterParams(q: Record<string, string>) {
    query.value = q
    wrapper = await mountSuspended(BudgetsListPage, {
      global: { stubs: { FilterEntityPicker: true, ModuleSlot: true } }
    })
    await flushPromises()
    const call = get.mock.calls.map(c => String(c[0])).find(u => u.startsWith(FILTER_URL))
    expect(call).toBeDefined()
    return new URL(call!, 'http://x').searchParams
  }

  it('forwards workflow status and professional to the payment filter', async () => {
    const params = await filterParams({
      payment_status: 'unpaid',
      status: 'accepted,sent',
      assigned_professional_id: 'u-1'
    })
    expect(params.getAll('status')).toEqual(['unpaid'])
    expect(params.getAll('budget_status')).toEqual(['accepted', 'sent'])
    expect(params.get('assigned_professional_id')).toBe('u-1')
  })

  it('sends only the payment status when no other filter is set', async () => {
    const params = await filterParams({ payment_status: 'paid' })
    expect(params.getAll('status')).toEqual(['paid'])
    expect(params.has('budget_status')).toBe(false)
    expect(params.has('assigned_professional_id')).toBe(false)
  })
})
