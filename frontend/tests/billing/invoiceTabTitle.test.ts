import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { computed, ref } from 'vue'
import InvoiceDetailPage from '#module-layers/billing/frontend/pages/invoices/[id]/index.vue'
import type { InvoiceDetail } from '~/types'

const invoiceState = ref<InvoiceDetail | null>(null)
const fetchInvoiceSpy = vi.fn(async () => invoiceState.value)

mockNuxtImport('useRoute', () => () => ({
  params: { id: 'inv-1' },
  query: {},
  fullPath: '/invoices/inv-1'
}))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => (key === 'nav.invoices' ? 'Invoices' : key),
  locale: ref('en')
}))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true, isAdmin: ref(true) }))
mockNuxtImport('useClinic', () => () => ({
  currentClinic: ref({ id: 'clinic-1', timezone: 'Europe/Madrid', currency: 'EUR' })
}))
mockNuxtImport('useClinicCountry', () => () => computed(() => 'ES'))
mockNuxtImport('useCurrency', () => () => ({
  format: (v: number | string | null | undefined) => `${Number(v || 0).toFixed(2)} €`
}))

vi.stubGlobal('useClinicNotificationChannels', () => ({
  documentButtonsForPatient: () => [],
  preferredChannel: ref('email'),
  ensureLoaded: vi.fn()
}))

vi.stubGlobal('useInvoices', () => ({
  currentInvoice: invoiceState,
  isLoading: ref(false),
  fetchInvoice: fetchInvoiceSpy,
  fetchOnAccountCandidates: vi.fn(async () => []),
  applyOnAccount: vi.fn(),
  recordPayment: vi.fn(),
  issueInvoice: vi.fn(),
  voidInvoice: vi.fn(),
  sendInvoice: vi.fn(),
  createCreditNote: vi.fn(),
  downloadPDF: vi.fn(),
  canEdit: () => false,
  canIssue: () => false,
  canRecordPayment: () => false,
  canApplyOnAccount: () => false,
  canVoid: () => false,
  canCreateCreditNote: () => false,
  canSend: () => false,
  formatCurrency: (v: number) => `${v.toFixed(2)} €`
}))

function makeInvoice(overrides: Partial<InvoiceDetail> = {}): InvoiceDetail {
  return {
    id: 'inv-1',
    clinic_id: 'clinic-1',
    patient_id: 'pat-1',
    invoice_number: 'FAC-2026-0001',
    sequential_number: 1,
    series_id: 'ser-1',
    budget_id: null,
    credit_note_for_id: null,
    status: 'issued',
    is_historical: false,
    issue_date: '2026-12-10',
    due_date: '2027-01-09',
    payment_term_days: 30,
    billing_name: 'María García López',
    billing_tax_id: '12345678Z',
    billing_address: null,
    billing_email: 'maria@example.test',
    subtotal: 60,
    total_discount: 0,
    total_tax: 0,
    total: 60,
    total_paid: 0,
    balance_due: 60,
    internal_notes: null,
    public_notes: null,
    compliance_data: null,
    document_hash: null,
    created_by: 'user-1',
    issued_by: 'user-1',
    created_at: '2026-12-10T10:00:00Z',
    updated_at: '2026-12-10T10:00:00Z',
    deleted_at: null,
    patient: {
      id: 'pat-1',
      first_name: 'María',
      last_name: 'García López',
      has_complete_billing_info: true
    },
    items: [],
    invoice_payments: [],
    ...overrides
  }
}

describe('Invoice detail page tab title (#1688)', () => {
  let wrapper: VueWrapper | undefined

  beforeEach(() => {
    invoiceState.value = null
    fetchInvoiceSpy.mockReset()
    fetchInvoiceSpy.mockImplementation(async () => invoiceState.value)
    document.title = ''
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = undefined
  })

  it('uses the generic section title while loading and the invoice number once loaded', async () => {
    wrapper = await mountSuspended(InvoiceDetailPage, { shallow: true })
    await flushPromises()

    await vi.waitFor(() => expect(document.title).toBe('Invoices'))

    invoiceState.value = makeInvoice({ invoice_number: 'FAC-2026-0001' })
    await vi.waitFor(() => expect(document.title).toBe('FAC-2026-0001'))
    expect(document.title).not.toContain('María')
    expect(document.title).not.toContain('García')
  })

  it('uses the generic section title for drafts without an invoice number or stale state', async () => {
    invoiceState.value = makeInvoice({ id: 'inv-other', invoice_number: 'FAC-2026-9999' })
    wrapper = await mountSuspended(InvoiceDetailPage, { shallow: true })
    await flushPromises()

    await vi.waitFor(() => expect(document.title).toBe('Invoices'))

    invoiceState.value = makeInvoice({ id: 'inv-1', status: 'draft', invoice_number: null })
    await vi.waitFor(() => expect(document.title).toBe('Invoices'))
  })
})
