import { mount } from '@vue/test-utils'
import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { describe, expect, it, vi } from 'vitest'
import PatientSectionEditModal from '../../module_layers/patients/frontend/components/patient/PatientSectionEditModal.vue'
import AdministrativeCard from '../../module_layers/patients/frontend/components/patient/info/AdministrativeCard.vue'

const put = vi.fn(async () => ({}))
mockNuxtImport('useApi', () => () => ({ put, del: vi.fn() }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
const stubs = {
  UModal: { template: '<div><slot name="content" /></div>' },
  UCard: { template: '<div><slot name="header" /><slot /><slot name="footer" /></div>' },
  UButton: { props: ['disabled'], emits: ['click'], template: '<button :disabled="disabled" @click="$emit(\'click\')"><slot /></button>' },
  UFormField: { props: ['label'], template: '<label :data-label="label"><slot /></label>' },
  UInput: { props: ['modelValue'], emits: ['update:modelValue'], template: '<input :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)">' },
  UBadge: { template: '<div><slot /></div>' }, UIcon: true, DataField: true
}
const guardian = { name: 'Lucía Ejemplo Prueba', relationship: 'parent', phone: '000000000', dni: '00000000T', email: 'lucia@ejemplo.invalid', address: 'Calle Demo 12' }
const patient = { id: 'p1', first_name: 'Hugo', last_name: 'Demo Ejemplo', address: { city: 'Granada', postal_code: '18000', province: 'Granada', country: 'ES' }, legal_guardian: guardian }
function modal(overrides = {}, extra = {}) {
  return mount(PatientSectionEditModal, { props: { open: true, section: 'billing', patient: { ...patient, ...overrides }, ...extra } as never, global: { stubs } })
}
function button(w: ReturnType<typeof modal>, text: string) {
  return w.findAll('button').find(b => b.text() === text)!
}
function input(w: ReturnType<typeof modal>, label: string) {
  return w.find(`label[data-label="${label}"] input`)
}

describe('guardian billing components', () => {
  it('copies into a draft without saving and cancel does not submit', async () => {
    put.mockClear()
    const w = modal()
    await button(w, 'patients.guardianBilling.use').trigger('click')
    expect((input(w, 'patients.billingName').element as HTMLInputElement).value).toBe(guardian.name)
    expect(w.text()).toContain('patients.guardianBilling.copied')
    expect(put).not.toHaveBeenCalled()
    await button(w, 'common.cancel').trigger('click')
    expect(put).not.toHaveBeenCalled()
    expect(w.emitted('update:open')).toEqual([[false]])
  })
  it('disables copying without DNI and offers guardian editing', async () => {
    const w = modal({ legal_guardian: { ...guardian, dni: '  ' } })
    expect(button(w, 'patients.guardianBilling.use').attributes('disabled')).toBeDefined()
    await button(w, 'patients.guardianBilling.editGuardian').trigger('click')
    expect(w.emitted('editGuardian')).toBeTruthy()
  })
  it('asks before replacement, clears old fields, and saves only when requested', async () => {
    put.mockClear()
    const w = modal({ billing_name: 'Empresa Demo', billing_email: 'old@ejemplo.invalid', billing_address: { city: 'Old' }, legal_guardian: { ...guardian, email: '', address: '' } })
    await button(w, 'patients.guardianBilling.use').trigger('click')
    expect(w.text()).toContain('Empresa Demo')
    expect(w.text()).toContain(guardian.name)
    await button(w, 'patients.guardianBilling.keep').trigger('click')
    expect((input(w, 'patients.billingName').element as HTMLInputElement).value).toBe('Empresa Demo')
    await button(w, 'patients.guardianBilling.use').trigger('click')
    await button(w, 'patients.guardianBilling.replace').trigger('click')
    expect((input(w, 'patients.billingEmail').element as HTMLInputElement).value).toBe('')
    expect((input(w, 'invoice.city').element as HTMLInputElement).value).toBe('')
    expect(w.text()).toContain('patients.guardianBilling.noEmail')
    expect(put).not.toHaveBeenCalled()
    await button(w, 'common.save').trigger('click')
    expect(put).toHaveBeenCalledOnce()
  })
  it('offers patient address parts and opens with an unsaved copy from the card', async () => {
    const w = modal({}, { copyGuardianOnOpen: true })
    await button(w, 'patients.guardianBilling.usePatientAddress').trigger('click')
    expect((input(w, 'invoice.city').element as HTMLInputElement).value).toBe('Granada')
    expect((input(w, 'invoice.postalCode').element as HTMLInputElement).value).toBe('18000')
  })
  it('shows the card action before billing and a notice after saving the guardian name', async () => {
    const w = mount(AdministrativeCard, { props: { patient, canEdit: true, isMinor: true } as never, global: { stubs } })
    expect(w.text()).toContain('patients.guardianBilling.cardMinor')
    await w.find('button.text-primary').trigger('click')
    expect(w.emitted('useGuardian')).toBeTruthy()
    await w.setProps({ patient: { ...patient, billing_name: guardian.name } } as never)
    expect(w.text()).toContain('patients.guardianBilling.cardCopied')
  })
})
