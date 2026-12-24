import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { formatPatientTabTitle } from '../../../backend/app/modules/patients/frontend/utils/patientTabTitle'
import PatientDetailPage from '#module-layers/patients/frontend/pages/patients/[id].vue'

const { get } = vi.hoisted(() => ({ get: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, del: vi.fn() }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useRoute', () => () => ({ params: { id: 'p-1' }, query: {}, fullPath: '/patients/p-1' }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => (key === 'nav.patients' ? 'Patients' : key),
  locale: ref('en')
}))
mockNuxtImport('usePermissions', () => () => ({ can: () => false }))

vi.stubGlobal('useMedicalHistory', () => ({
  medicalHistory: ref(null),
  isLoaded: ref(false),
  error: ref(null),
  isSaving: ref(false),
  fetchMedicalHistory: vi.fn(),
  saveMedicalHistory: vi.fn()
}))

describe('formatPatientTabTitle', () => {
  it('formats first name and uppercased first surname initial with dot', () => {
    expect(formatPatientTabTitle({ first_name: 'María', last_name: 'García López' }, 'Patients')).toBe('María G.')
  })

  it('preserves compound first names as stored', () => {
    expect(formatPatientTabTitle({ first_name: 'María José', last_name: 'Pérez Gómez' }, 'Patients')).toBe('María José P.')
  })

  it('uses the first word of surnames with particles like "de la"', () => {
    expect(formatPatientTabTitle({ first_name: 'Carlos', last_name: 'de la Torre' }, 'Patients')).toBe('Carlos D.')
    expect(formatPatientTabTitle({ first_name: 'Ana', last_name: '  de   la Cruz ' }, 'Patients')).toBe('Ana D.')
  })

  it('uppercases accented surname initials properly', () => {
    expect(formatPatientTabTitle({ first_name: 'Lucía', last_name: 'álvarez' }, 'Patients')).toBe('Lucía Á.')
    expect(formatPatientTabTitle({ first_name: 'Óscar', last_name: 'ñíguez' }, 'Patients')).toBe('Óscar Ñ.')
  })

  it('returns first name only when surname is empty or missing', () => {
    expect(formatPatientTabTitle({ first_name: 'María', last_name: '' }, 'Patients')).toBe('María')
    expect(formatPatientTabTitle({ first_name: 'María', last_name: '   ' }, 'Patients')).toBe('María')
    expect(formatPatientTabTitle({ first_name: 'María', last_name: null }, 'Patients')).toBe('María')
    expect(formatPatientTabTitle({ first_name: 'María' }, 'Patients')).toBe('María')
  })

  it('falls back to section title when patient or first name is empty', () => {
    expect(formatPatientTabTitle({ first_name: '', last_name: '' }, 'Patients')).toBe('Patients')
    expect(formatPatientTabTitle({ first_name: '   ', last_name: '   ' }, 'Patients')).toBe('Patients')
    expect(formatPatientTabTitle({ first_name: '', last_name: 'García' }, 'Patients')).toBe('Patients')
    expect(formatPatientTabTitle(null, 'Patients')).toBe('Patients')
    expect(formatPatientTabTitle(undefined, 'Patients')).toBe('Patients')
  })
})

describe('Patient detail page tab title (#1688)', () => {
  let wrapper: VueWrapper | undefined

  beforeEach(() => {
    get.mockReset()
    clearNuxtData()
    document.title = ''
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = undefined
  })

  it('shows the generic section title while loading and María G. after load', async () => {
    let resolveExtended!: (value: { data: { id: string, first_name: string, last_name: string } }) => void
    const extendedPromise = new Promise<{ data: { id: string, first_name: string, last_name: string } }>((resolve) => {
      resolveExtended = resolve
    })

    get.mockImplementation((url: string) => {
      if (url === '/api/v1/patients/p-1/extended') return extendedPromise
      return Promise.resolve({ data: null })
    })

    const mountPromise = mountSuspended(PatientDetailPage, { shallow: true })

    await vi.waitFor(() => expect(document.title).toBe('Patients'))
    expect(document.title).not.toContain('p-1')

    resolveExtended({ data: { id: 'p-1', first_name: 'María', last_name: 'García López' } })
    wrapper = await mountPromise
    await flushPromises()

    await vi.waitFor(() => expect(document.title).toBe('María G.'))
    expect(document.title).not.toContain('García')
  })

  it('keeps the generic section title on 404/error and never exposes the id', async () => {
    get.mockImplementation((url: string) => {
      if (url === '/api/v1/patients/p-1/extended') {
        return Promise.reject({ statusCode: 404 })
      }
      return Promise.resolve({ data: null })
    })

    wrapper = await mountSuspended(PatientDetailPage, { shallow: true })
    await flushPromises()

    await vi.waitFor(() => expect(document.title).toBe('Patients'))
    expect(document.title).not.toContain('p-1')
  })
})
