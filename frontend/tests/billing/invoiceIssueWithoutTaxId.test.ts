import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import InvoiceDetailPage from '#module-layers/billing/frontend/pages/invoices/[id]/index.vue'
import { patientBillingEditPath, useInvoices } from '#module-layers/billing/frontend/composables/useInvoices'
import type { EntityAction } from '~/components/shared/EntityActionBar.vue'

// #1627: issuing without a recipient tax id is a backend / compliance-hook
// decision. Without a hook, guide the user to the required billing data.

const { push, toastAdd, get, post } = vi.hoisted(() => ({
  push: vi.fn(),
  toastAdd: vi.fn(),
  get: vi.fn(),
  post: vi.fn()
}))

mockNuxtImport('useApi', () => () => ({ get, post }))
mockNuxtImport('useCurrency', () => () => ({ format: String }))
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

vi.stubGlobal('useInvoices', useInvoices)
vi.stubGlobal('patientBillingEditPath', patientBillingEditPath)
vi.stubGlobal('useClinicNotificationChannels', () => ({
  documentButtonsForPatient: () => [],
  preferredChannel: ref(null),
  ensureLoaded: vi.fn()
}))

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
  EntityCriticalBanner: {
    props: ['title', 'cta'],
    template: '<button data-test="critical" @click="cta.onClick">{{ title }} {{ cta.label }}</button>'
  },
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

async function mountInvoicePage(hasCompleteBillingInfo: boolean, required = false) {
  get.mockResolvedValue({
    data: { ...makeDraftInvoice(hasCompleteBillingInfo), recipient_tax_id_required: required }
  })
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
    post.mockReset()
    get.mockReset()
  })

  it('keeps the normal Issue action and opens confirmation with no-tax-id notice when tax id is missing', async () => {
    const wrapper = await mountInvoicePage(false)
    try {
      const issueBtn = wrapper.get('[data-action-key="issue"]')
      expect(issueBtn.text()).toBe('invoice.actions.issue')
      expect(issueBtn.attributes('data-action-icon')).toBe('i-lucide-send')

      expect(wrapper.find('[data-test="critical"]').exists()).toBe(false)
      expect(wrapper.text()).toContain('invoice.noTaxId')
      expect(wrapper.text()).toContain('invoice.noTaxIdHint')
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

  it('uses the critical banner and redirects to billing when the tax id is required', async () => {
    const wrapper = await mountInvoicePage(false, true)
    try {
      const banner = wrapper.get('[data-test="critical"]')
      const issue = wrapper.get('[data-action-key="issue"]')
      expect(banner.text()).toContain('invoice.criticalBanner.billingIncomplete.title')
      expect(issue.text()).toBe('invoice.criticalBanner.billingIncomplete.cta')
      expect(wrapper.text()).not.toContain('invoice.noTaxIdHint')
      for (const button of [banner, issue]) {
        push.mockClear()
        await button.trigger('click')
        expect(push).toHaveBeenCalledWith('/patients/pat-1?tab=info&edit=billing&returnTo=%2Finvoices%2Finv-1')
        expect(wrapper.find('[data-test="modal"]').exists()).toBe(false)
      }
    } finally {
      wrapper.unmount()
    }
  })

  it('omits the no-tax-id warning line in the confirmation modal when billing info is complete', async () => {
    const wrapper = await mountInvoicePage(true, true)
    try {
      const issueBtn = wrapper.get('[data-action-key="issue"]')
      expect(issueBtn.text()).toBe('invoice.actions.issue')
      expect(wrapper.text()).not.toContain('invoice.noTaxIdHint')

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
    post.mockRejectedValueOnce({
      statusCode: 400,
      data: {
        message: 'Recipient tax ID required for this amount'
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

      expect(post).toHaveBeenCalledWith('/api/v1/billing/invoices/inv-1/issue', {}, expect.anything())
      expect(toastAdd).toHaveBeenCalledWith(expect.objectContaining({
        title: 'common.error',
        description: 'Recipient tax ID required for this amount',
        color: 'error'
      }))
    } finally {
      wrapper.unmount()
    }
  })
})
