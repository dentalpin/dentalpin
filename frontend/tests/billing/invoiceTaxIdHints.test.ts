import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, describe, expect, it, vi } from 'vitest'
import NewInvoice from '#module-layers/billing/frontend/pages/invoices/new.vue'
import FromBudget from '#module-layers/billing/frontend/pages/invoices/from-budget/[budgetId].vue'

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({
  get,
  post: async () => ({ data: { summaries: {} } })
}))
mockNuxtImport('useClinic', () => () => ({
  currentClinic: ref({ id: 'clinic-1' }),
  defaultPaymentTermDays: ref(30)
}))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('useCurrency', () => () => ({ format: String }))
mockNuxtImport('useRoute', () => () => ({ params: { budgetId: 'b1' }, query: {}, fullPath: '/invoices/new' }))

const patient = { id: 'p1', has_complete_billing_info: false }
const budget = { id: 'b1', items: [], patient }
vi.stubGlobal('useInvoices', () => ({}))
vi.stubGlobal('useBudgets', () => ({ fetchBudget: async () => budget }))
afterAll(() => vi.unstubAllGlobals())

describe.each([true, false])('recipient tax id required = %s', (required) => {
  it.each(['new', 'from-budget'])('shows the corresponding hint on %s', async (page) => {
    get.mockImplementation(async (url: string) => {
      if (url === '/api/v1/billing/issue-requirements') return { data: { recipient_tax_id_required: required } }
      if (url === '/api/v1/budget/budgets/b1') return { data: budget }
      if (url === '/api/v1/patients/p1') return { data: patient }
      return { data: [] }
    })
    const wrapper = await mountSuspended(page === 'new' ? NewInvoice : FromBudget, {
      global: {
        mocks: { patientBillingEditPath: () => '/patients/p1' },
        stubs: {
          PatientVisualSelector: { name: 'PatientVisualSelector', template: '<div />' },
          NewInvoiceItemModal: true
        }
      }
    })
    try {
      await flushPromises()
      if (page === 'new') {
        wrapper.getComponent({ name: 'PatientVisualSelector' }).vm.$emit('update:modelValue', patient)
        await flushPromises()
      }
      const original = 'invoice.billingDataIncompleteHint'
      const informational = 'invoice.noTaxIdHint'
      expect(wrapper.text()).toContain(required ? original : informational)
      expect(wrapper.text()).not.toContain(required ? informational : original)
    } finally {
      wrapper.unmount()
    }
  })
})
