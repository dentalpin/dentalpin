import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import LegalGuardianForm from '../../../backend/app/modules/patients_clinical/frontend/components/patient/LegalGuardianForm.vue'

const apiGet = vi.fn()
const canMock = vi.fn(() => true)

mockNuxtImport('useApi', () => () => ({ get: apiGet }))
mockNuxtImport('usePermissions', () => () => ({ can: canMock }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params?: Record<string, string>) =>
    params ? `${key}:${JSON.stringify(params)}` : key
}))

describe('LegalGuardianForm lookup (FC)', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    apiGet.mockReset()
    canMock.mockReset()
    canMock.mockReturnValue(true)
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.clearAllMocks()
  })

  it('hides lookup when readonly or lacking guardian write/read permissions', async () => {
    const readonlyWrapper = await mountSuspended(LegalGuardianForm, {
      props: { modelValue: null, readonly: true } as never
    })
    expect(readonlyWrapper.find('input[data-test="guardian-lookup-input"]').exists()).toBe(false)

    canMock.mockReturnValue(false)
    const noPermWrapper = await mountSuspended(LegalGuardianForm, {
      props: { modelValue: null, readonly: false } as never
    })
    expect(noPermWrapper.find('input[data-test="guardian-lookup-input"]').exists()).toBe(false)
  })

  it('searches candidates with keyboard navigation, copies fields without changing relationship, and shows notice', async () => {
    apiGet.mockImplementation(async (url: string) => {
      if (url === '/api/v1/patients_clinical/legal-guardian-candidates') {
        return {
          data: [
            {
              source: 'patient',
              source_id: 'pat-1',
              name: 'Lucía Demo Ejemplo',
              dni_masked: '*****678A',
              phone: '+34612345678'
            }
          ]
        }
      }
      if (url === '/api/v1/patients_clinical/legal-guardian-candidates/patient/pat-1') {
        return {
          data: {
            source: 'patient',
            source_id: 'pat-1',
            name: 'Lucía Demo Ejemplo',
            dni: '12345678A',
            phone: '+34612345678',
            email: 'lucia@ejemplo.invalid',
            address: 'Calle Ejemplo 12'
          }
        }
      }
      throw new Error(`Unexpected GET ${url}`)
    })

    const wrapper = await mountSuspended(LegalGuardianForm, {
      props: {
        modelValue: {
          name: '',
          relationship: 'grandparent',
          dni: undefined,
          phone: '',
          email: undefined,
          address: undefined,
          notes: 'Existing note'
        },
        excludePatientId: 'child-99'
      } as never
    })
    await flushPromises()

    await wrapper.get('[data-test="guardian-search"]').trigger('click')
    const searchInput = wrapper.find('input[data-test="guardian-lookup-input"]')
    expect(searchInput.exists()).toBe(true)

    await searchInput.setValue('Lucía')
    vi.advanceTimersByTime(300)
    await flushPromises()

    expect(apiGet).toHaveBeenCalledWith(
      '/api/v1/patients_clinical/legal-guardian-candidates',
      { query: { q: 'Lucía', exclude_patient_id: 'child-99' } }
    )

    // Results render in normal document flow (not absolute) so modal grows to show rows
    const listbox = wrapper.find('[role="listbox"]')
    expect(listbox.exists()).toBe(true)
    expect(listbox.classes()).not.toContain('absolute')
    expect(listbox.classes()).toContain('max-h-60')
    expect(listbox.classes()).toContain('overflow-y-auto')

    // Results show masked DNI, never raw DNI
    const options = wrapper.findAll('[role="option"]')
    expect(options).toHaveLength(1)
    expect(options[0]!.text()).toContain('Lucía Demo Ejemplo')
    expect(options[0]!.text()).toContain('*****678A')
    expect(options[0]!.text()).not.toContain('12345678A')

    // Keyboard select: ArrowDown + Enter
    await searchInput.trigger('keydown', { key: 'ArrowDown' })
    await searchInput.trigger('keydown', { key: 'Enter' })
    await wrapper.get('[data-test="guardian-lookup-confirm"]').trigger('click')
    await flushPromises()

    expect(apiGet).toHaveBeenCalledWith(
      '/api/v1/patients_clinical/legal-guardian-candidates/patient/pat-1'
    )

    const emitted = wrapper.emitted('update:modelValue')!.at(-1)![0] as Record<string, unknown>
    expect(emitted.name).toBe('Lucía Demo Ejemplo')
    expect(emitted.dni).toBe('12345678A')
    expect(emitted.phone).toBe('+34612345678')
    expect(emitted.email).toBe('lucia@ejemplo.invalid')
    expect(emitted.address).toBe('Calle Ejemplo 12')
    // Relationship and notes untouched
    expect(emitted.relationship).toBe('grandparent')
    expect(emitted.notes).toBe('Existing note')

    // Shows copied notice
    expect(wrapper.find('[role="status"]').text()).toContain('patients.legalGuardian.lookup.copiedFrom')
    expect(wrapper.find('[role="status"]').text()).toContain('Lucía Demo Ejemplo')
  })

  it('asks for confirmation before overwriting existing guardian data', async () => {
    apiGet.mockImplementation(async (url: string) => {
      if (url === '/api/v1/patients_clinical/legal-guardian-candidates') {
        return {
          data: [
            {
              source: 'guardian',
              source_id: 'child-2',
              name: 'Carlos Demo Ejemplo',
              dni_masked: '*****677K',
              phone: '+34611222333'
            }
          ]
        }
      }
      if (url === '/api/v1/patients_clinical/legal-guardian-candidates/guardian/child-2') {
        return {
          data: {
            source: 'guardian',
            source_id: 'child-2',
            name: 'Carlos Demo Ejemplo',
            dni: '44556677K',
            phone: '+34611222333',
            email: 'carlos@ejemplo.invalid',
            address: 'Avenida Ejemplo 3'
          }
        }
      }
      throw new Error(`Unexpected GET ${url}`)
    })

    const wrapper = await mountSuspended(LegalGuardianForm, {
      props: {
        modelValue: {
          name: 'Ana Demo Ejemplo',
          relationship: 'parent',
          dni: '99999999R',
          phone: '600000001'
        }
      } as never
    })
    await flushPromises()

    await wrapper.get('[data-test="guardian-search"]').trigger('click')
    const searchInput = wrapper.find('input[data-test="guardian-lookup-input"]')
    await searchInput.setValue('Carlos')
    vi.advanceTimersByTime(300)
    await flushPromises()

    await wrapper.find('[role="option"]').trigger('click')
    await flushPromises()

    // Confirmation dialog shown; detail endpoint NOT called yet
    const dialog = wrapper.find('[role="alertdialog"]')
    expect(dialog.exists()).toBe(true)
    expect(apiGet).toHaveBeenCalledTimes(1)

    // Cancel keeps previous data
    await dialog.find('[data-test="guardian-lookup-cancel"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alertdialog"]').exists()).toBe(false)
    expect(apiGet).toHaveBeenCalledTimes(1)

    // Select again and confirm -> overwrites fields
    await searchInput.trigger('focus')
    await flushPromises()
    await wrapper.find('[role="option"]').trigger('click')
    await flushPromises()
    await wrapper.find('[data-test="guardian-lookup-confirm"]').trigger('click')
    await flushPromises()

    const emitted = wrapper.emitted('update:modelValue')!.at(-1)![0] as Record<string, unknown>
    expect(emitted.name).toBe('Carlos Demo Ejemplo')
    expect(emitted.dni).toBe('44556677K')
    expect(emitted.phone).toBe('+34611222333')
  })

  it('shows no-results state and keeps manual entry working', async () => {
    apiGet.mockResolvedValue({ data: [] })

    const wrapper = await mountSuspended(LegalGuardianForm, {
      props: {
        modelValue: { name: '', relationship: 'parent', phone: '' }
      } as never
    })
    await flushPromises()

    await wrapper.get('[data-test="guardian-search"]').trigger('click')
    const searchInput = wrapper.find('input[data-test="guardian-lookup-input"]')
    await searchInput.setValue('Inexistente')
    vi.advanceTimersByTime(300)
    await flushPromises()

    expect(wrapper.text()).toContain('patients.legalGuardian.lookup.noResults')
    await wrapper.get('[data-test="guardian-prefill"]').trigger('click')
    expect(wrapper.get<HTMLInputElement>('[data-test="guardian-name"]').element.value).toBe('Inexistente')
  })

  it('ignores stale in-flight lookup responses after selecting a candidate or clearing the query', async () => {
    let resolveSlowSearch: ((value: unknown) => void) | null = null
    let searchCount = 0

    apiGet.mockImplementation(async (url: string, opts?: { query?: { q?: string } }) => {
      if (url === '/api/v1/patients_clinical/legal-guardian-candidates') {
        searchCount++
        if (searchCount === 1) {
          return {
            data: [
              {
                source: 'patient',
                source_id: 'pat-1',
                name: 'Lucía Demo Ejemplo',
                dni_masked: '*****678A',
                phone: '+34612345678'
              }
            ]
          }
        }
        return new Promise((resolve) => {
          resolveSlowSearch = resolve
        })
      }
      if (url === '/api/v1/patients_clinical/legal-guardian-candidates/patient/pat-1') {
        return {
          data: {
            source: 'patient',
            source_id: 'pat-1',
            name: 'Lucía Demo Ejemplo',
            dni: '12345678A',
            phone: '+34612345678',
            email: 'lucia@ejemplo.invalid',
            address: 'Calle Ejemplo 12'
          }
        }
      }
      throw new Error(`Unexpected GET ${url} (${JSON.stringify(opts)})`)
    })

    const wrapper = await mountSuspended(LegalGuardianForm, {
      props: {
        modelValue: {
          name: 'Ana Demo Ejemplo',
          relationship: 'parent',
          dni: '99999999R',
          phone: '600000001'
        }
      } as never
    })
    await flushPromises()

    await wrapper.get('[data-test="guardian-search"]').trigger('click')
    const searchInput = wrapper.find('input[data-test="guardian-lookup-input"]')

    // 1. Fast search -> open replace confirmation for Lucía
    await searchInput.setValue('Lucía')
    vi.advanceTimersByTime(300)
    await flushPromises()

    await wrapper.find('[role="option"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alertdialog"]').exists()).toBe(true)

    // 2. Start a slow search while confirmation is pending
    await searchInput.setValue('Carlos')
    vi.advanceTimersByTime(300)
    await flushPromises()
    expect(resolveSlowSearch).not.toBeNull()

    // 3. Confirm selecting Lucía -> applies candidate and closes list
    await wrapper.find('[data-test="guardian-lookup-confirm"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="listbox"]').exists()).toBe(false)

    // 4. Slow search resolves afterwards -> must NOT reopen listbox with stale results
    resolveSlowSearch!({
      data: [
        {
          source: 'guardian',
          source_id: 'child-9',
          name: 'Carlos Demo Anterior',
          dni_masked: '*****999Z',
          phone: '+34699999999'
        }
      ]
    })
    await flushPromises()
    expect(wrapper.find('[role="listbox"]').exists()).toBe(false)

    await wrapper.get('[data-test="guardian-search"]').trigger('click')
    const nextSearch = wrapper.get('input[data-test="guardian-lookup-input"]')
    // 5. Slow search followed by clearing query to < 2 chars -> must NOT reopen listbox
    resolveSlowSearch = null
    await nextSearch.setValue('Marta')
    vi.advanceTimersByTime(300)
    await flushPromises()
    expect(resolveSlowSearch).not.toBeNull()

    await nextSearch.setValue('M')
    await flushPromises()
    expect(wrapper.find('[role="listbox"]').exists()).toBe(false)

    resolveSlowSearch!({
      data: [
        {
          source: 'guardian',
          source_id: 'child-10',
          name: 'Marta Demo Anterior',
          dni_masked: '*****111M',
          phone: '+34611111111'
        }
      ]
    })
    await flushPromises()
    expect(wrapper.find('[role="listbox"]').exists()).toBe(false)
  })
})
