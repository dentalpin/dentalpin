import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import InvoiceDetailPage from '#module-layers/billing/frontend/pages/invoices/[id]/index.vue'
import type { EntityAction } from '~/components/shared/EntityActionBar.vue'

// #1627: issuing without a recipient tax id is a backend / compliance-hook
// decision. The draft invoice page must keep the normal Issue action and open
// the confirmation modal instead of redirecting to patient billing.

const { push, toastAdd, issueInvoice, invoiceRef, fetchInvoice } = vi.hoisted(() => ({
  push: vi.fn(),
  toastAdd: vi.fn(),
  issueInvoice: vi.fn(),
  invoiceRef: { current: null as Record<string, unknown> | null },
  fetchInvoice: vi.fn()
}))

const currentInvoice = ref<Record<string, unknown> | null>(null)
const isLoading = ref(false)

mockNuxtImport('useRoute', () => () => ({
  params: { id: 'inv-1' },
  query: {},
  fullPath: '/invoices/inv-1'
}))
mockNuxtImport('useRouter', () => () => ({ push, replace: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('useToast', () => () => ({ add: toastAdd }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => ['billing.read', 'billing.write'].includes(p)
}))
mockNuxtImport('useClinic', () => () => ({
  currentClinic: ref({ id: 'clinic-1', country: 'ES' })
}))

vi.stubGlobal('useInvoices', () => ({
  currentInvoice,
  isLoading,
  fetchInvoice: async (id: string) => {
    fetchInvoice(id)
    currentInvoice.value = invoiceRef.current
    return invoiceRef.current
  },
  issueInvoice,
  voidInvoice: vi.fn(),
  sendInvoice: vi.fn(),
  createCreditNote: vi.fn(),
  downloadPDF: vi.fn(),
  canEdit: (inv: { status: string, is_historical?: boolean }) => !inv.is_historical && inv.status === 'draft',
  canIssue: (inv: { status: string, is_historical?: boolean }) => !inv.is_historical && inv.status === 'draft',
  canRecordPayment: () => false,
  canVoid: () => false,
  canCreateCreditNote: () => false,
  canSend: () => false,
  formatCurrency: (n: number) => `${n} €`
}))

vi.stubGlobal('useClinicNotificationChannels', () => ({
  documentButtonsForPatient: () => [],
  preferredChannel: ref(null),
  ensureLoaded: vi.fn()
}))

vi.stubGlobal('patientBillingEditPath', (patientId: string, returnTo: string) =>
  `/patients/${patientId}?tab=info&edit=billing&returnTo=${encodeURIComponent(returnTo)}`
)

afterAll(() => vi.unstubAllGlobals())

const EntityActionBarStub = defineComponent({
  props: {
    primary: { type: Array as () => EntityAction[], default: () => [] },
    overflow: { type: Array as () => EntityAction[], default: () => [] }
  },
  setup(props) {
    return () => h('div', { 'data-test': 'action-bar' }, props.primary.map(action =>
      h('button', {
        'type': 'button',
        'data-action-key': action.key,
        'data-action-icon': action.icon,
        'onClick': action.onClick
      }, action.label)
    ))
  }
})

const UModalStub = defineComponent({
  props: {
    open: { type: Boolean, default: false },
    title: { type: String, default: '' }
  },
  emits: ['update:open'],
  setup(props, { slots }) {
    return () => props.open
      ? h('div', { 'data-test': 'modal', 'data-title': props.title }, [
          slots.body?.(),
          slots.footer?.()
        ])
      : null
  }
})

const stubs = {
  DetailPageHeader: { template: '<div><slot name="status" /><slot name="subtitle" /><slot name="actions" /></div>' },
  EntityActionBar: EntityActionBarStub,
  EntityStatusChips: true,
  EntityCriticalBanner: true,
  EntityTotalsCard: true,
  EntityInfoCard: true,
  ModuleSlot: true,
  InvoiceCollectModal: true,
  NuxtLink: { props: ['to'], template: '<a :href="to"><slot /></a>' },
  UCard: { template: '<div><slot name="header" /><slot /></div>' },
  UButton: {
    props: ['disabled', 'loading'],
    emits: ['click'],
    template: '<button type="button" :disabled="disabled" @click="$emit(\'click\')"><slot /></button>'
  },
  UIcon: true,
  USkeleton: true,
  UFormField: { template: '<div><slot /></div>' },
  UTextarea: true,
  UModal: UModalStub
}

function makeDraftInvoice(hasCompleteBillingInfo: boolean) {
  return {
    id: 'inv-1',
    invoice_number: null,
    status: 'draft',
    is_historical: false,
    subtotal: 120,
    total_discount: 0,
    total_tax: 0,
    total: 120,
    total_paid: 0,
    balance_due: 120,
    billing_name: null,
    billing_tax_id: null,
    items: [
      {
        id: 'item-1',
        description: 'Revision',
        quantity: 1,
        unit_price: 120,
        line_discount: 0,
        line_total: 120,
        vat_rate: 0
      }
    ],
    patient: {
      id: 'pat-1',
      first_name: 'Ana',
      last_name: 'Ruiz',
      email: 'ana@example.com',
      phone: '600000001',
      has_complete_billing_info: hasCompleteBillingInfo
    }
  }
}

async function mountInvoicePage(hasCompleteBillingInfo: boolean) {
  invoiceRef.current = makeDraftInvoice(hasCompleteBillingInfo)
  currentInvoice.value = null
  const wrapper = await mountSuspended(InvoiceDetailPage, {
    global: { stubs }
  })
  await flushPromises()
  return wrapper
}

describe('Invoice detail issue without tax id (#1627)', () => {
  beforeEach(() => {
    push.mockClear()
    toastAdd.mockClear()
    issueInvoice.mockReset()
    fetchInvoice.mockClear()
  })

  it('keeps the normal Issue action and opens confirmation with no-tax-id notice when tax id is missing', async () => {
    const wrapper = await mountInvoicePage(false)
    try {
      const issueBtn = wrapper.get('[data-action-key="issue"]')
      expect(issueBtn.text()).toBe('invoice.actions.issue')
      expect(issueBtn.attributes('data-action-icon')).toBe('i-lucide-send')

      expect(wrapper.text()).toContain('invoice.billingDataIncomplete')
      expect(wrapper.text()).toContain('invoice.billingDataIncompleteHint')
      expect(wrapper.text()).toContain('invoice.editPatientBilling')

      await issueBtn.trigger('click')
      await flushPromises()

      expect(push).not.toHaveBeenCalled()
      const modal = wrapper.get('[data-test="modal"][data-title="invoice.actions.issue"]')
      expect(modal.text()).toContain('invoice.confirmations.issue')
      expect(modal.text()).toContain('invoice.confirmations.issueWithoutTaxId')
    } finally {
      wrapper.unmount()
    }
  })

  it('omits the no-tax-id warning line in the confirmation modal when billing info is complete', async () => {
    const wrapper = await mountInvoicePage(true)
    try {
      const issueBtn = wrapper.get('[data-action-key="issue"]')
      expect(issueBtn.text()).toBe('invoice.actions.issue')
      expect(wrapper.text()).not.toContain('invoice.billingDataIncompleteHint')

      await issueBtn.trigger('click')
      await flushPromises()

      const modal = wrapper.get('[data-test="modal"][data-title="invoice.actions.issue"]')
      expect(modal.text()).toContain('invoice.confirmations.issue')
      expect(modal.text()).not.toContain('invoice.confirmations.issueWithoutTaxId')
    } finally {
      wrapper.unmount()
    }
  })

  it('surfaces backend rejection messages in the error toast when issuing fails', async () => {
    issueInvoice.mockRejectedValueOnce({
      statusCode: 400,
      data: {
        message: 'Cannot issue invoice: incomplete billing data. billing_tax_id is required (update patient billing info)'
      }
    })

    const wrapper = await mountInvoicePage(false)
    try {
      await wrapper.get('[data-action-key="issue"]').trigger('click')
      await flushPromises()

      const modal = wrapper.get('[data-test="modal"][data-title="invoice.actions.issue"]')
      const confirmBtn = modal.findAll('button').find(b => b.text() === 'invoice.actions.issue')!
      await confirmBtn.trigger('click')
      await flushPromises()

      expect(issueInvoice).toHaveBeenCalledWith('inv-1')
      expect(toastAdd).toHaveBeenCalledWith(expect.objectContaining({
        title: 'common.error',
        description: 'Cannot issue invoice: incomplete billing data. billing_tax_id is required (update patient billing info)',
        color: 'error'
      }))
    } finally {
      wrapper.unmount()
    }
  })
})
