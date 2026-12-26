import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import ContactInfoCard from '../../module_layers/patients/frontend/components/patient/info/ContactInfoCard.vue'
import PersonalInfoCard from '../../module_layers/patients/frontend/components/patient/info/PersonalInfoCard.vue'

/**
 * The Info cards used to hide any field without a value, so staff could not
 * tell that gender, document, profession, workplace, notes or the home
 * address exist, or that they are missing. They now always render, with an
 * em dash when empty.
 */
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  te: () => false,
  locale: ref('es')
}))

const basePatient = {
  id: 'pt1',
  first_name: 'Test',
  last_name: 'Patient',
  status: 'active'
}

function row(text: string, label: string) {
  const start = text.indexOf(label)
  expect(start, `${label} is rendered`).toBeGreaterThanOrEqual(0)
  return text.slice(start + label.length).trimStart()
}

describe('PersonalInfoCard empty fields', () => {
  it('renders every editable row with a dash when there is no value', async () => {
    const wrapper = await mountSuspended(PersonalInfoCard, {
      props: { canEdit: false, patient: basePatient as never }
    })
    const text = wrapper.text()
    for (const label of [
      'patients.dateOfBirth',
      'patients.gender.label',
      'patients.nationalId',
      'patients.profession',
      'patients.workplace',
      'patients.notes'
    ]) {
      expect(row(text, label).startsWith('—'), label).toBe(true)
    }
  })

  it('shows the values when they exist', async () => {
    const wrapper = await mountSuspended(PersonalInfoCard, {
      props: {
        canEdit: false,
        patient: {
          ...basePatient,
          gender: 'female',
          national_id: '12345678Z',
          national_id_type: 'dni',
          profession: 'Teacher',
          workplace: 'School',
          notes: 'Prefers mornings'
        } as never
      }
    })
    const text = wrapper.text()
    expect(text).toContain('DNI: 12345678Z')
    expect(row(text, 'patients.profession').startsWith('Teacher')).toBe(true)
    expect(row(text, 'patients.workplace').startsWith('School')).toBe(true)
    expect(row(text, 'patients.notes').startsWith('Prefers mornings')).toBe(true)
  })
})

describe('ContactInfoCard address', () => {
  const props = { canEdit: false, isMinor: false }

  it('renders the address row with a dash when there is no address', async () => {
    const wrapper = await mountSuspended(ContactInfoCard, {
      props: { ...props, patient: basePatient as never }
    })
    expect(row(wrapper.text(), 'patients.contactInfo.address').startsWith('—')).toBe(true)
  })

  it('shows the address lines when there is one', async () => {
    const wrapper = await mountSuspended(ContactInfoCard, {
      props: {
        ...props,
        patient: {
          ...basePatient,
          address: { street: 'Main St 1', city: 'Springfield', postal_code: '12345', province: 'Region', country: 'ES' }
        } as never
      }
    })
    const text = row(wrapper.text(), 'patients.contactInfo.address')
    expect(text).toContain('Main St 1')
    expect(text).toContain('12345 Springfield')
  })
})
