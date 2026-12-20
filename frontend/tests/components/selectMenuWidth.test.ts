import { mount } from '@vue/test-utils'
import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { describe, expect, it, vi } from 'vitest'
import RefundConfirmModal from '../../module_layers/payments/frontend/components/RefundConfirmModal.vue'

/**
 * A select's menu opened exactly as wide as its trigger, so a select sized
 * to a short value ("Other") showed its longer options cut to "Dupl…".
 * The menu now grows to fit its options everywhere, and the refund modal's
 * selects take the full field width like the inputs around them.
 */
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
vi.stubGlobal('usePayments', () => ({ refund: vi.fn() }))

describe('select menu width', () => {
  it('lets select and select-menu dropdowns grow to fit their options', () => {
    const ui = useAppConfig().ui as Record<string, { slots?: { content?: string } }>
    expect(ui.select?.slots?.content).toContain('min-w-fit')
    expect(ui.selectMenu?.slots?.content).toContain('min-w-fit')
  })

  it('gives the refund method and reason selectors the full field width', () => {
    const wrapper = mount(RefundConfirmModal, {
      props: { open: true, paymentId: 'pay-1', defaultAmount: 30, defaultMethod: 'card' },
      global: {
        stubs: {
          UModal: { template: '<div><slot name="body" /><slot name="footer" /></div>' },
          UFormField: { props: ['label'], template: '<label :data-label="label"><slot /></label>' },
          UInput: true,
          UButton: true,
          USelect: true
        }
      }
    })
    for (const label of ['payments.patientPanel.refundModal.method', 'payments.patientPanel.refundModal.reason']) {
      expect(wrapper.get(`[data-label="${label}"] u-select-stub`).classes()).toContain('w-full')
    }
    wrapper.unmount()
  })
})
