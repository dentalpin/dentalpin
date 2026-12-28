import { mount } from '@vue/test-utils'
import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import PatientSectionEditModal from '../../module_layers/patients/frontend/components/patient/PatientSectionEditModal.vue'

/**
 * #1942: the consent wizard saves the ID document, birth date and phone to
 * the patient while the patient page keeps the copy it loaded before. The
 * edit modal opened from that copy sent every field, so fixing only the
 * email wrote the consent's values back as null. A save now sends only
 * the fields the user changed.
 */
const put = vi.fn(async () => ({}))
mockNuxtImport('useApi', () => () => ({ put, del: vi.fn() }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string, fallback?: string) => fallback ?? key }))

const stubs = {
  UModal: { template: '<div><slot name="content" /></div>' },
  UCard: { template: '<div><slot name="header" /><slot /><slot name="footer" /></div>' },
  UButton: { emits: ['click'], template: '<button @click="$emit(\'click\')"><slot /></button>' },
  UFormField: { props: ['label'], template: '<label :data-label="label"><slot /></label>' },
  UInput: {
    props: ['modelValue'],
    emits: ['update:modelValue'],
    template: '<input :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)">'
  },
  UTextarea: true,
  USelect: true,
  USwitch: true,
  EmergencyContactForm: true,
  LegalGuardianForm: true,
  MedicalHistoryForm: true
}

function mountModal(section: string, patient: Record<string, unknown>) {
  return mount(PatientSectionEditModal, {
    props: { open: true, section, patient } as never,
    global: { stubs }
  })
}

async function save(wrapper: ReturnType<typeof mountModal>) {
  const button = wrapper.findAll('button').find(b => b.text() === 'common.save')!
  await button.trigger('click')
  await nextTick()
  return put.mock.calls.at(-1) as unknown as [string, Record<string, unknown>]
}

function input(wrapper: ReturnType<typeof mountModal>, label: string) {
  return wrapper.find(`label[data-label="${label}"] input`)
}

describe('PatientSectionEditModal sends only changed fields (#1942)', () => {
  beforeEach(() => put.mockClear())

  it('does not null data saved since the page loaded the patient', async () => {
    // The patient as the page loaded it, before the consent wizard saved
    // the missing ID document, birth date and phone.
    const stale = {
      id: 'p1', first_name: 'Ana', last_name: 'García', phone: null, email: 'ana@x.es',
      date_of_birth: null, national_id: null, national_id_type: null,
      preferred_language: 'es', address: null, billing_address: null
    }
    const wrapper = mountModal('demographics', stale)
    await input(wrapper, 'patients.email').setValue('ana@clinic.es')

    const [url, body] = await save(wrapper)
    expect(url).toBe('/api/v1/patients/p1/extended')
    expect(body).toEqual({ email: 'ana@clinic.es' })
  })

  it('still sends null when the user clears a field', async () => {
    const wrapper = mountModal('demographics', {
      id: 'p1', first_name: 'Ana', last_name: 'García', phone: '600111222',
      date_of_birth: '1980-05-04', national_id: '12345678Z', preferred_language: 'es', address: null
    })
    await input(wrapper, 'patients.phone').setValue('')
    await input(wrapper, 'patients.nationalId').setValue('')

    const [, body] = await save(wrapper)
    expect(body).toEqual({ phone: null, national_id: null })
  })
})
