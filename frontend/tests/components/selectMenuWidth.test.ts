import { mount } from '@vue/test-utils'
import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { USelect, USelectMenu } from '#components'
import { useAppConfig } from '#imports'
import { describe, expect, it, vi } from 'vitest'
import RefundConfirmModal from '../../module_layers/payments/frontend/components/RefundConfirmModal.vue'

/**
 * A select's menu opened exactly as wide as its trigger, so a select sized
 * to a short value ("Other") showed its longer options cut to "Dupl…".
 * The menu now grows to fit its options up to the available viewport width
 * (with a clamped trigger-width minimum and truncatable option labels), and
 * the refund modal's selects take the full field width like the inputs around
 * them.
 */
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
vi.stubGlobal('usePayments', () => ({ refund: vi.fn() }))

describe('select menu width', () => {
  it.each([
    {
      name: 'select',
      component: USelect,
      triggerWidth: 'w-(--reka-select-trigger-width)',
      minWidth: 'min-w-[min(var(--reka-select-trigger-width),var(--reka-select-content-available-width))]',
      maxWidth: 'max-w-(--reka-select-content-available-width)'
    },
    {
      name: 'selectMenu',
      component: USelectMenu,
      triggerWidth: 'w-(--reka-combobox-trigger-width)',
      minWidth: 'min-w-[min(var(--reka-combobox-trigger-width),var(--reka-combobox-content-available-width))]',
      maxWidth: 'max-w-(--reka-combobox-content-available-width)'
    }
  ] as const)(
    'lets $name content grow to fit its options within the available width and renders truncatable labels',
    async ({ name, component, triggerWidth, minWidth, maxWidth }) => {
      const configuredClasses = useAppConfig().ui?.[name]?.slots?.content?.split(/\s+/) ?? []
      expect(configuredClasses).toContain('w-max')
      expect(configuredClasses).toContain(minWidth)
      expect(configuredClasses).toContain(maxWidth)
      expect(configuredClasses).not.toContain('min-w-fit')

      const wrapper = await mountSuspended(component, {
        props: { open: true, portal: false, items: ['Short', 'A much longer option label'] }
      })
      try {
        const contentClasses = wrapper.get('[data-slot="content"]').classes()
        expect(contentClasses).toContain('w-max')
        expect(contentClasses).toContain(minWidth)
        expect(contentClasses).toContain(maxWidth)
        expect(contentClasses).not.toContain(triggerWidth)
        expect(contentClasses).not.toContain('min-w-fit')

        const labels = wrapper.findAll('[data-slot="itemLabel"]')
        expect(labels.map(label => label.text())).toEqual(['Short', 'A much longer option label'])
        expect(labels.every(label => label.classes().includes('truncate'))).toBe(true)
      } finally {
        wrapper.unmount()
      }
    }
  )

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
