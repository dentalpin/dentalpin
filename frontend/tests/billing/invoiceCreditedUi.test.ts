import { describe, expect, it, vi } from 'vitest'
import { mountSuspended, mockNuxtImport } from '@nuxt/test-utils/runtime'
import { defineComponent, h, ref } from 'vue'
import type { InvoiceDetail } from '~/types'

const invoiceState = ref<InvoiceDetail | null>(null)
const fetchInvoiceMock = vi.fn(async () => invoiceState.value)
const fetchOnAccountCandidatesMock = vi.fn(async () => [
  { id: 'pay-1', payment_date: '2026-11-01', method: 'cash', amount: 50, available: 50 }
])

mockNuxtImport('useRoute', () => () => ({ params: { id: 'inv-1' }, query: {}, fullPath: '/invoices/inv-1' }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useClinic', () => () => ({ currentClinic: ref({ id: 'c1', currency: 'EUR' }) }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params?: Record<string, unknown>) =>
    params ? `${key}:${JSON.stringify(params)}` : key,
  locale: ref('es')
}))

vi.stubGlobal('useClinicNotificationChannels', () => ({
  documentButtonsForPatient: () => [],
  preferredChannel: ref('email'),
  ensureLoaded: vi.fn()
}))
vi.stubGlobal('useInvoices', () => ({
  currentInvoice: invoiceState,
  isLoading: ref(false),
  fetchInvoice: fetchInvoiceMock,
  fetchOnAccountCandidates: fetchOnAccountCandidatesMock,
  issueInvoice: vi.fn(),
  voidInvoice: vi.fn(),
  sendInvoice: vi.fn(),
  createCreditNote: vi.fn(),
  downloadPDF: vi.fn(),
  canEdit: () => false,
  canIssue: () => false,
  canRecordPayment: (inv: InvoiceDetail) =>
    !inv.is_historical && !inv.credit_note_for_id && !inv.is_fully_credited && ['issued', 'partial'].includes(inv.status) && Number(inv.balance_due) > 0,
  canApplyOnAccount: (inv: InvoiceDetail) =>
    !inv.is_historical && inv.credit_note_for_id == null && inv.budget_id == null && !inv.is_fully_credited && ['issued', 'partial'].includes(inv.status) && Number(inv.balance_due) > 0,
  canVoid: () => false,
  canCreateCreditNote: () => true,
  canSend: () => true,
  formatCurrency: (v: number | string) => `${Number(v).toFixed(2)} €`
}))

const DetailPageHeaderStub = defineComponent({
  setup(_, { slots }) {
    return () => h('header', [slots.status?.(), slots.actions?.()])
  }
})
const EntityStatusChipsStub = defineComponent({
  props: { chips: { type: Array, required: true } },
  setup(props) {
    return () => h('div', { 'data-testid': 'chips' }, (props.chips as Array<{ key: string, label: string }>).map(c =>
      h('span', { 'data-chip': c.key }, c.label)
    ))
  }
})
const EntityActionBarStub = defineComponent({
  props: { primary: { type: Array, required: true }, overflow: { type: Array, required: true } },
  setup(props) {
    return () => h('div', { 'data-testid': 'actions' }, (props.primary as Array<{ key: string, label: string }>).map(a =>
      h('button', { 'data-action': a.key }, a.label)
    ))
  }
})
const EntityTotalsCardStub = defineComponent({
  props: { lines: { type: Array, required: true } },
  setup(props) {
    return () => h('div', { 'data-testid': 'totals' }, (props.lines as Array<{ key: string, value: number }>).map(l =>
      h('div', { 'data-total': l.key }, String(l.value))
    ))
  }
})

function makeInvoice(overrides: Partial<InvoiceDetail>): InvoiceDetail {
  return {
    id: 'inv-1',
    clinic_id: 'c1',
    patient_id: 'p1',
    invoice_number: 'FAC-2026-0001',
    sequential_number: 1,
    series_id: 's1',
    status: 'issued',
    is_historical: false,
    issue_date: '2026-01-01',
    due_date: '2026-01-15',
    payment_term_days: 14,
    billing_name: 'Paciente Sintetico',
    subtotal: 50,
    total_discount: 0,
    total_tax: 0,
    total: 50,
    total_paid: 0,
    balance_due: 0,
    credited_total: 50,
    is_fully_credited: true,
    created_by: 'u1',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    recipient_tax_id_required: true,
    items: [],
    invoice_payments: [],
    ...overrides
  }
}

describe('invoice detail credited badges and hidden payment buttons', () => {
  it('shows Credited chip, 0 balance, no overdue chip, and hides payment/on-account buttons when fully credited', async () => {
    invoiceState.value = makeInvoice({
      total: 50,
      credited_total: 50,
      balance_due: 0,
      is_fully_credited: true
    })
    const Page = (await import('#module-layers/billing/frontend/pages/invoices/[id]/index.vue')).default
    const wrapper = await mountSuspended(Page, {
      global: {
        stubs: {
          DetailPageHeader: DetailPageHeaderStub,
          EntityStatusChips: EntityStatusChipsStub,
          EntityActionBar: EntityActionBarStub,
          EntityTotalsCard: EntityTotalsCardStub,
          EntityInfoCard: true,
          EntityCriticalBanner: true,
          ModuleSlot: true,
          InvoiceCollectModal: true,
          InvoiceApplyOnAccountModal: true,
          UCard: { template: '<div><slot /><slot name="header" /></div>' },
          UModal: true,
          UButton: true,
          UIcon: true,
          USkeleton: true,
          NuxtLink: true
        }
      }
    })

    expect(wrapper.find('[data-chip="status"]').text()).toBe('invoice.status.issued')
    expect(wrapper.find('[data-chip="credited"]').text()).toBe('invoice.credited')
    expect(wrapper.find('[data-chip="overdue"]').exists()).toBe(false)
    expect(wrapper.find('[data-action="recordPayment"]').exists()).toBe(false)
    expect(wrapper.find('[data-action="applyOnAccount"]').exists()).toBe(false)
    expect(wrapper.find('[data-total="credited"]').text()).toBe('50')
    expect(wrapper.find('[data-total="pending"]').text()).toBe('0')
  })

  it('shows Partially credited chip with amount and keeps payment actions when partially credited', async () => {
    invoiceState.value = makeInvoice({
      total: 50,
      credited_total: 20,
      balance_due: 30,
      is_fully_credited: false
    })
    const Page = (await import('#module-layers/billing/frontend/pages/invoices/[id]/index.vue')).default
    const wrapper = await mountSuspended(Page, {
      global: {
        stubs: {
          DetailPageHeader: DetailPageHeaderStub,
          EntityStatusChips: EntityStatusChipsStub,
          EntityActionBar: EntityActionBarStub,
          EntityTotalsCard: EntityTotalsCardStub,
          EntityInfoCard: true,
          EntityCriticalBanner: true,
          ModuleSlot: true,
          InvoiceCollectModal: true,
          InvoiceApplyOnAccountModal: true,
          UCard: { template: '<div><slot /><slot name="header" /></div>' },
          UModal: true,
          UButton: true,
          UIcon: true,
          USkeleton: true,
          NuxtLink: true
        }
      }
    })

    expect(wrapper.find('[data-chip="partiallyCredited"]').text()).toContain('invoice.partiallyCredited')
    expect(wrapper.find('[data-chip="partiallyCredited"]').text()).toContain('20.00 €')
    expect(wrapper.find('[data-chip="overdue"]').exists()).toBe(true)
    expect(wrapper.find('[data-action="recordPayment"]').exists()).toBe(true)
    expect(wrapper.find('[data-action="applyOnAccount"]').exists()).toBe(true)
    expect(wrapper.find('[data-total="pending"]').text()).toBe('30')
  })
})
