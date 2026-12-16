import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { computed, ref } from 'vue'
import InvoiceApplyOnAccountModal from '#module-layers/billing/frontend/components/InvoiceApplyOnAccountModal.vue'
import InvoiceCollectModal from '#module-layers/billing/frontend/components/InvoiceCollectModal.vue'
import InvoiceDetailPage from '#module-layers/billing/frontend/pages/invoices/[id]/index.vue'
import type { InvoiceDetail, OnAccountPaymentCandidate } from '~/types'

// #1637: Apply existing on-account payments to a manual (non-budget) invoice.
// Covers:
// 1. Action + balance hint visible only when candidates exist for an eligible manual invoice.
// 2. Apply modal preselects candidate payments FIFO up to the invoice balance due.
// 3. Record-payment modal warns when on-account money is available and offers to apply it instead.

const invoiceState = ref<InvoiceDetail | null>(null)
const candidatesMock = ref<OnAccountPaymentCandidate[]>([])
const applyOnAccountSpy = vi.fn(async () => ({
  links: [],
  invoice_status: 'paid' as const,
  total_paid: 60,
  balance_due: 0,
  applied_amount: 60
}))
const recordPaymentSpy = vi.fn()
const fetchInvoiceSpy = vi.fn(async () => invoiceState.value)
const fetchCandidatesSpy = vi.fn(async () => candidatesMock.value)

mockNuxtImport('useRoute', () => () => ({
  params: { id: 'inv-1' },
  query: {},
  fullPath: '/invoices/inv-1'
}))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params?: Record<string, unknown>) =>
    params ? `${key}:${JSON.stringify(params)}` : key,
  locale: ref('en')
}))
mockNuxtImport('useToast', () => () => ({
  add: vi.fn()
}))
mockNuxtImport('usePermissions', () => () => ({
  can: () => true,
  isAdmin: ref(true)
}))
mockNuxtImport('useClinic', () => () => ({
  currentClinic: ref({ id: 'clinic-1', timezone: 'Europe/Madrid', currency: 'EUR' })
}))
mockNuxtImport('useClinicCountry', () => () => computed(() => 'ES'))
mockNuxtImport('useCurrency', () => () => ({
  format: (v: number | string | null | undefined) => `${Number(v || 0).toFixed(2)} €`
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
    billing_name: 'Ana Demo',
    billing_tax_id: '12345678Z',
    billing_address: null,
    billing_email: 'ana@example.test',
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
      first_name: 'Ana',
      last_name: 'Demo',
      has_complete_billing_info: true
    },
    items: [],
    invoice_payments: [],
    ...overrides
  }
}

const sampleCandidates: OnAccountPaymentCandidate[] = [
  { id: 'pay-1', payment_date: '2026-12-01', method: 'card', amount: 30, available: 30 },
  { id: 'pay-2', payment_date: '2026-12-05', method: 'cash', amount: 40, available: 40 },
  { id: 'pay-3', payment_date: '2026-12-08', method: 'bank_transfer', amount: 50, available: 50 }
]

vi.stubGlobal('useClinicNotificationChannels', () => ({
  documentButtonsForPatient: () => [],
  preferredChannel: ref('email'),
  ensureLoaded: vi.fn()
}))

vi.stubGlobal('useInvoices', () => ({
  currentInvoice: invoiceState,
  isLoading: ref(false),
  fetchInvoice: fetchInvoiceSpy,
  fetchOnAccountCandidates: fetchCandidatesSpy,
  applyOnAccount: applyOnAccountSpy,
  recordPayment: recordPaymentSpy,
  issueInvoice: vi.fn(),
  voidInvoice: vi.fn(),
  sendInvoice: vi.fn(),
  createCreditNote: vi.fn(),
  downloadPDF: vi.fn(),
  canEdit: (inv: InvoiceDetail) => !inv.is_historical && inv.status === 'draft',
  canIssue: (inv: InvoiceDetail) => !inv.is_historical && inv.status === 'draft',
  canRecordPayment: (inv: InvoiceDetail) => !inv.is_historical && ['issued', 'partial'].includes(inv.status),
  canApplyOnAccount: (inv: InvoiceDetail) =>
    !inv.is_historical && inv.credit_note_for_id == null && inv.budget_id == null && ['issued', 'partial'].includes(inv.status),
  canVoid: (inv: InvoiceDetail) => !inv.is_historical && inv.status === 'draft',
  canCreateCreditNote: () => false,
  canSend: () => true,
  formatCurrency: (v: number | string | null | undefined) => `${Number(v || 0).toFixed(2)} €`
}))

describe('apply on-account payments to manual invoice (#1637)', () => {
  afterEach(() => {
    invoiceState.value = null
    candidatesMock.value = []
    vi.clearAllMocks()
  })

  it('shows the Apply payments on account action and hint only when candidates exist for a manual invoice', async () => {
    invoiceState.value = makeInvoice()
    candidatesMock.value = [sampleCandidates[0]!]

    const wrapperWith = await mountSuspended(InvoiceDetailPage, {
      global: {
        stubs: {
          InvoiceCollectModal: true,
          InvoiceApplyOnAccountModal: true,
          ModuleSlot: true
        }
      }
    })
    await flushPromises()
    try {
      expect(wrapperWith.text()).toContain('invoice.actions.applyOnAccount')
      expect(wrapperWith.text()).toContain('invoice.onAccount.patientBalanceHint')
      expect(fetchCandidatesSpy).toHaveBeenCalledWith('inv-1')
    } finally {
      wrapperWith.unmount()
    }

    // No candidates → hidden
    vi.clearAllMocks()
    candidatesMock.value = []
    const wrapperEmpty = await mountSuspended(InvoiceDetailPage, {
      global: {
        stubs: {
          InvoiceCollectModal: true,
          InvoiceApplyOnAccountModal: true,
          ModuleSlot: true
        }
      }
    })
    await flushPromises()
    try {
      expect(wrapperEmpty.text()).not.toContain('invoice.actions.applyOnAccount')
      expect(wrapperEmpty.text()).not.toContain('invoice.onAccount.patientBalanceHint')
    } finally {
      wrapperEmpty.unmount()
    }

    // Budget invoice → candidates not even fetched, action hidden
    vi.clearAllMocks()
    invoiceState.value = makeInvoice({ budget_id: 'bud-1' })
    candidatesMock.value = [sampleCandidates[0]!]
    const wrapperBudget = await mountSuspended(InvoiceDetailPage, {
      global: {
        stubs: {
          InvoiceCollectModal: true,
          InvoiceApplyOnAccountModal: true,
          ModuleSlot: true
        }
      }
    })
    await flushPromises()
    try {
      expect(fetchCandidatesSpy).not.toHaveBeenCalled()
      expect(wrapperBudget.text()).not.toContain('invoice.actions.applyOnAccount')
    } finally {
      wrapperBudget.unmount()
    }
  })

  it('preselects candidates FIFO up to balance due and submits selected payment_ids', async () => {
    const wrapper = await mountSuspended(InvoiceApplyOnAccountModal, {
      props: {
        open: true,
        invoiceId: 'inv-1',
        invoiceNumber: 'FAC-2026-0001',
        patientName: 'Ana Demo',
        balanceDue: 60,
        candidates: sampleCandidates
      },
      global: {
        stubs: {
          UModal: {
            props: ['open', 'title', 'description'],
            template: '<div v-if="open"><slot name="body" /><slot name="footer" /></div>'
          }
        }
      }
    })
    await flushPromises()
    try {
      const checkboxes = wrapper.findAll('input[type="checkbox"]')
      expect(checkboxes).toHaveLength(3)
      // 30 + 40 >= 60 → first two checked FIFO, third unchecked
      expect((checkboxes[0]!.element as HTMLInputElement).checked).toBe(true)
      expect((checkboxes[1]!.element as HTMLInputElement).checked).toBe(true)
      expect((checkboxes[2]!.element as HTMLInputElement).checked).toBe(false)

      // Confirm submits the FIFO-selected IDs
      const confirmBtn = wrapper.findAll('button').find(b => b.text().includes('invoice.onAccount.confirm'))
      expect(confirmBtn).toBeDefined()
      await confirmBtn!.trigger('click')
      await flushPromises()

      expect(applyOnAccountSpy).toHaveBeenCalledWith('inv-1', {
        payment_ids: ['pay-1', 'pay-2']
      })
    } finally {
      wrapper.unmount()
    }
  })

  it('shows on-account warning with apply-instead button inside the record-payment modal', async () => {
    const wrapperWith = await mountSuspended(InvoiceCollectModal, {
      props: {
        open: true,
        invoiceId: 'inv-1',
        invoiceNumber: 'FAC-2026-0001',
        patientName: 'Ana Demo',
        balanceDue: 60,
        total: 60,
        availableOnAccount: 70
      },
      global: {
        stubs: {
          UModal: {
            props: ['open', 'title', 'description'],
            template: '<div v-if="open"><slot name="body" /><slot name="footer" /></div>'
          }
        }
      }
    })
    await flushPromises()
    try {
      expect(wrapperWith.text()).toContain('invoice.collect.onAccountWarningTitle')
      expect(wrapperWith.text()).toContain('invoice.collect.onAccountWarningHint')
      const switchBtn = wrapperWith.findAll('button').find(b => b.text().includes('invoice.collect.applyOnAccountInstead'))
      expect(switchBtn).toBeDefined()
      await switchBtn!.trigger('click')
      expect(wrapperWith.emitted('apply-on-account')).toHaveLength(1)
    } finally {
      wrapperWith.unmount()
    }

    // Without available on-account money → no warning
    const wrapperWithout = await mountSuspended(InvoiceCollectModal, {
      props: {
        open: true,
        invoiceId: 'inv-1',
        invoiceNumber: 'FAC-2026-0001',
        patientName: 'Ana Demo',
        balanceDue: 60,
        total: 60,
        availableOnAccount: 0
      },
      global: {
        stubs: {
          UModal: {
            props: ['open', 'title', 'description'],
            template: '<div v-if="open"><slot name="body" /><slot name="footer" /></div>'
          }
        }
      }
    })
    await flushPromises()
    try {
      expect(wrapperWithout.text()).not.toContain('invoice.collect.onAccountWarningTitle')
    } finally {
      wrapperWithout.unmount()
    }
  })
})
