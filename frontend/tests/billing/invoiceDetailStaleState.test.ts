import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { useState } from '#imports'
import InvoiceDetailPage from '#module-layers/billing/frontend/pages/invoices/[id]/index.vue'
import { patientBillingEditPath, useInvoices } from '#module-layers/billing/frontend/composables/useInvoices'

// #1810: `invoices:current` is shared state. Opening invoice B after A must
// not render A while B loads, nor keep A on screen when B fails to load.

const { get, pending } = vi.hoisted(() => ({
  get: vi.fn(),
  pending: { resolve: undefined as undefined | ((v: unknown) => void), reject: undefined as undefined | ((e: unknown) => void) }
}))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn() }))
mockNuxtImport('useCurrency', () => () => ({ format: String }))
mockNuxtImport('useRoute', () => () => ({
  params: { id: 'inv-B' },
  query: {},
  fullPath: '/invoices/inv-B'
}))
mockNuxtImport('useRouter', () => () => ({ push: vi.fn(), replace: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useClinic', () => () => ({
  currentClinic: ref({ id: 'clinic-1', country: 'ES' })
}))

vi.stubGlobal('useInvoices', useInvoices)
vi.stubGlobal('patientBillingEditPath', patientBillingEditPath)
vi.stubGlobal('useClinicNotificationChannels', () => ({
  documentButtonsForPatient: () => [],
  preferredChannel: ref(null),
  ensureLoaded: vi.fn()
}))

afterAll(() => vi.unstubAllGlobals())

function invoiceA() {
  return {
    id: 'inv-A',
    clinic_id: 'clinic-1',
    patient_id: 'pat-A',
    invoice_number: 'FAC-2026-0007',
    status: 'issued',
    is_historical: false,
    issue_date: '2026-12-10',
    due_date: '2027-01-09',
    billing_name: 'Alice Previous',
    subtotal: 60,
    total_discount: 0,
    total_tax: 0,
    total: 60,
    total_paid: 0,
    balance_due: 60,
    compliance_data: null,
    created_at: '2026-12-10T10:00:00Z',
    updated_at: '2026-12-10T10:00:00Z',
    patient: { id: 'pat-A', first_name: 'Alice', last_name: 'Previous', has_complete_billing_info: true },
    items: [],
    invoice_payments: []
  }
}

/** Leave invoice A in the shared state, as the previous detail page does. */
function leaveInvoiceAInState() {
  useState('invoices:current').value = invoiceA()
}

describe('invoice detail opened after another invoice (#1810)', () => {
  let wrapper: VueWrapper | undefined

  beforeEach(() => {
    get.mockReset()
    get.mockImplementation((url: string) => {
      if (url.includes('/billing/invoices/inv-B')) {
        return new Promise((resolve, reject) => {
          pending.resolve = resolve
          pending.reject = reject
        })
      }
      return Promise.resolve({ data: [] })
    })
    leaveInvoiceAInState()
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = undefined
  })

  it('shows the skeleton, not the previous invoice, while the new one loads', async () => {
    wrapper = await mountSuspended(InvoiceDetailPage, { shallow: true })
    await flushPromises()

    expect(get).toHaveBeenCalledWith('/api/v1/billing/invoices/inv-B')
    expect(wrapper.html()).not.toContain('FAC-2026-0007')
    expect(wrapper.html()).not.toContain('Alice')
    expect(wrapper.text()).not.toContain('invoice.notFound')
  })

  it('shows not found, not the previous invoice, when the new one fails to load', async () => {
    wrapper = await mountSuspended(InvoiceDetailPage, { shallow: true })
    await flushPromises()
    pending.reject?.(new Error('404'))
    await flushPromises()

    expect(wrapper.html()).not.toContain('FAC-2026-0007')
    expect(wrapper.text()).toContain('invoice.notFound')
  })

  it('fetchInvoice drops a different invoice from the shared state', async () => {
    const { currentInvoice, fetchInvoice } = useInvoices()
    const loading = fetchInvoice('inv-B')
    expect(currentInvoice.value).toBeNull()
    pending.reject?.(new Error('404'))
    expect(await loading).toBeNull()
    expect(currentInvoice.value).toBeNull()
  })

  it('fetchInvoice keeps the same invoice on screen while refreshing it', async () => {
    const { currentInvoice, fetchInvoice } = useInvoices()
    get.mockImplementation(() => new Promise(() => {}))
    void fetchInvoice('inv-A')
    expect(currentInvoice.value?.id).toBe('inv-A')
  })
})
