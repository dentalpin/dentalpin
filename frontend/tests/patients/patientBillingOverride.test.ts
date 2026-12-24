import { mount } from '@vue/test-utils'
import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import PatientSectionEditModal from '#module-layers/patients/frontend/components/patient/PatientSectionEditModal.vue'
import AdministrativeCard from '#module-layers/patients/frontend/components/patient/info/AdministrativeCard.vue'

// #1627: billing fields are overrides for third-party payers; when left empty,
// invoices use the patient's own data. The modal and administrative card must
// state this explicitly and show patient values as placeholders only.

const put = vi.fn(async () => ({}))
mockNuxtImport('useApi', () => () => ({ put, del: vi.fn() }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string, fallback?: string) => fallback ?? key }))

const modalStubs = {
  UModal: { template: '<div><slot name="content" /></div>' },
  UCard: { template: '<div><slot name="header" /><slot /><slot name="footer" /></div>' },
  UButton: { emits: ['click'], template: '<button @click="$emit(\'click\')"><slot /></button>' },
  UFormField: { props: ['label'], template: '<label :data-label="label"><slot /></label>' },
  UInput: {
    props: ['modelValue', 'placeholder'],
    emits: ['update:modelValue'],
    template: '<input :value="modelValue" :placeholder="placeholder" @input="$emit(\'update:modelValue\', $event.target.value)">'
  },
  UTextarea: true,
  USelect: true,
  USwitch: true,
  EmergencyContactForm: true,
  LegalGuardianForm: true,
  MedicalHistoryForm: true
}

const cardStubs = {
  UCard: { template: '<div><slot name="header" /><slot /></div>' },
  UButton: { template: '<button><slot /></button>' },
  UBadge: { template: '<span data-test="badge"><slot /></span>' },
  UIcon: true,
  DataField: {
    props: ['label', 'value'],
    template: '<div><dt>{{ label }}</dt><dd><slot>{{ value || "—" }}</slot></dd></div>'
  }
}

function makePatient(overrides: Record<string, unknown> = {}) {
  return {
    id: 'pat-1',
    first_name: 'Ana',
    last_name: 'García',
    phone: '600000001',
    email: 'ana@example.com',
    national_id: '12345678Z',
    national_id_type: 'dni',
    preferred_language: 'es',
    address: {
      street: 'Calle Sol 10',
      city: 'Madrid',
      postal_code: '28001',
      province: 'Madrid',
      country: 'ES'
    },
    billing_name: null,
    billing_tax_id: null,
    billing_email: null,
    billing_address: null,
    has_complete_billing_info: true,
    ...overrides
  }
}

function mountBillingModal(p: Record<string, unknown>) {
  return mount(PatientSectionEditModal, {
    props: { open: true, section: 'billing', patient: p } as never,
    global: { stubs: modalStubs }
  })
}

function inputFor(wrapper: ReturnType<typeof mountBillingModal>, label: string) {
  return wrapper.get(`label[data-label="${label}"] input`)
}

describe('Patient billing override UX (#1627)', () => {
  beforeEach(() => put.mockClear())

  it('renders the override help text and uses patient values as placeholders without prefilling inputs', () => {
    const wrapper = mountBillingModal(makePatient())
    try {
      expect(wrapper.text()).toContain('patients.billingOverrideHelp')

      const expected: Array<[string, string]> = [
        ['patients.billingName', 'Ana García'],
        ['patients.billingTaxId', '12345678Z'],
        ['patients.billingEmail', 'ana@example.com'],
        ['invoice.street', 'Calle Sol 10'],
        ['invoice.city', 'Madrid'],
        ['invoice.postalCode', '28001'],
        ['invoice.province', 'Madrid'],
        ['invoice.country', 'ES']
      ]

      for (const [label, placeholder] of expected) {
        const el = inputFor(wrapper, label)
        expect(el.attributes('placeholder')).toBe(placeholder)
        if (label !== 'invoice.country') {
          expect((el.element as HTMLInputElement).value).toBe('')
        }
      }
    } finally {
      wrapper.unmount()
    }
  })

  it.each(['street', 'city', 'postalCode', 'province'])('drops the entire address fallback when %s is entered', async (line) => {
    const wrapper = mountBillingModal(makePatient())
    try {
      const input = inputFor(wrapper, `invoice.${line}`)
      await input.setValue('Example')
      for (const field of ['street', 'city', 'postalCode', 'province', 'country']) {
        expect(inputFor(wrapper, `invoice.${field}`).attributes('placeholder')).toBeUndefined()
      }
      expect(inputFor(wrapper, 'patients.billingEmail').attributes('placeholder')).toBe('ana@example.com')
      await input.setValue('  ')
      expect(inputFor(wrapper, 'invoice.city').attributes('placeholder')).toBe('Madrid')
    } finally {
      wrapper.unmount()
    }
  })

  it('does not use a passport as the tax id placeholder', () => {
    const wrapper = mountBillingModal(makePatient({
      national_id: 'PA998877',
      national_id_type: 'passport',
      has_complete_billing_info: false
    }))
    try {
      expect(inputFor(wrapper, 'patients.billingTaxId').attributes('placeholder')).toBe('NIF/CIF')
    } finally {
      wrapper.unmount()
    }
  })

  it('still sends nulls when saving with empty billing fields', async () => {
    const wrapper = mountBillingModal(makePatient())
    try {
      const saveBtn = wrapper.findAll('button').find(b => b.text() === 'common.save')!
      await saveBtn.trigger('click')
      await nextTick()

      expect(put).toHaveBeenCalledTimes(1)
      const [url, body] = put.mock.calls[0] as unknown as [string, Record<string, unknown>]
      expect(url).toBe('/api/v1/patients/pat-1/extended')
      expect(body).toEqual({
        billing_name: null,
        billing_tax_id: null,
        billing_email: null,
        billing_address: null
      })
    } finally {
      wrapper.unmount()
    }
  })

  it('explains the billing override fallback on AdministrativeCard', () => {
    const wrapper = mount(AdministrativeCard, {
      props: { patient: makePatient({ has_complete_billing_info: false }), canEdit: true } as never,
      global: { stubs: cardStubs }
    })
    try {
      expect(wrapper.text()).toContain('patients.billingOverrideHelp')
      expect(wrapper.get('[data-test="badge"]').text()).toContain('patients.billingIncomplete')
    } finally {
      wrapper.unmount()
    }
  })
})
