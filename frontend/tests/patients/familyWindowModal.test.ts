import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import FamilyWindowModal from '../../../backend/app/modules/patients_clinical/frontend/components/patient/FamilyWindowModal.vue'

const apiGet = vi.fn()
const apiPost = vi.fn()
const apiPut = vi.fn()
const canMock = vi.fn((_perm: string) => true)
const activeModulesRef = ref<Array<{ name: string, navigation: unknown[] }> | null>([
  { name: 'patients', navigation: [] },
  { name: 'patients_clinical', navigation: [] },
  { name: 'patient_relationships', navigation: [] }
])
const ensureLoadedMock = vi.fn(async () => {})
const publishMock = vi.fn()

mockNuxtImport('useApi', () => () => ({
  get: apiGet,
  post: apiPost,
  put: apiPut
}))
mockNuxtImport('usePermissions', () => () => ({ can: canMock }))
mockNuxtImport('useModules', () => () => ({
  active: activeModulesRef,
  ensureLoaded: ensureLoadedMock
}))
mockNuxtImport('useActiveModulesState', () => () => activeModulesRef)
mockNuxtImport('useDataBus', () => () => ({
  publish: publishMock,
  on: vi.fn()
}))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params?: Record<string, unknown>) =>
    params ? `${key}:${JSON.stringify(params)}` : key
}))

const originPatient = {
  id: 'child-origin',
  clinic_id: 'clinic-1',
  first_name: 'Lucía',
  last_name: 'Vega Ruiz',
  phone: '+34600111222',
  email: 'familia.vega@example.com',
  date_of_birth: '2016-05-10',
  national_id: '00000001A',
  notes: 'Sensitive origin notes',
  status: 'active',
  do_not_contact: false,
  address: {
    street: 'Calle Sol 12',
    postal_code: '28001',
    city: 'Madrid',
    country: 'ES'
  },
  legal_guardian: {
    name: 'Elena Vega',
    relationship: 'parent',
    dni: '12345678Z',
    phone: '+34600111222',
    email: 'elena@example.com',
    address: 'Calle Sol 12, Madrid'
  }
}

function setupDefaultGets() {
  apiGet.mockImplementation(async (url: string, opts?: { query?: Record<string, string> }) => {
    if (url === '/api/v1/patients_clinical/patients/child-origin/family') {
      return {
        data: {
          patient_id: 'child-origin',
          current_guardian: {
            name: 'Elena Vega',
            relationship: 'parent',
            dni_masked: '*****678Z',
            phone: '+34600111222',
            email: 'elena@example.com',
            address: 'Calle Sol 12, Madrid',
            matched_patient_id: 'parent-patient-1'
          },
          derived_siblings: [
            {
              patient_id: 'child-derived',
              first_name: 'Mateo',
              last_name: 'Vega Ruiz',
              full_name: 'Mateo Vega Ruiz',
              date_of_birth: '2018-03-14',
              phone: '+34600111222',
              guardian_name: 'Elena Vega',
              guardian_dni_masked: '*****678Z',
              guardian_relationship: 'parent',
              match_reason: 'same_guardian_dni',
              is_suggestion: false
            }
          ],
          suggestions: [
            {
              patient_id: 'child-sugg-phone',
              first_name: 'Sofía',
              last_name: 'Vega Ruiz',
              full_name: 'Sofía Vega Ruiz',
              date_of_birth: '2020-07-01',
              phone: '+34600111222',
              guardian_name: null,
              guardian_dni_masked: null,
              guardian_phone: null,
              guardian_relationship: null,
              match_reasons: ['same_phone'],
              is_suggestion: true
            },
            {
              patient_id: 'child-other-guardian',
              first_name: 'Leo',
              last_name: 'Vega Ruiz',
              full_name: 'Leo Vega Ruiz',
              date_of_birth: '2014-01-20',
              phone: '+34600111222',
              guardian_name: 'Carlos Otro',
              guardian_dni_masked: '*****999X',
              guardian_phone: '+34699000111',
              guardian_relationship: 'parent',
              match_reasons: ['same_address'],
              is_suggestion: true
            }
          ]
        }
      }
    }
    if (url === '/api/v1/patient_relationships/patients/child-origin/relationships') {
      return { data: [] }
    }
    if (url.startsWith('/api/v1/patients')) {
      const q = (opts?.query?.search || '').toLowerCase()
      if (q.includes('hugo')) {
        return {
          data: [
            {
              id: 'existing-hugo',
              first_name: 'Hugo',
              last_name: 'Vega Ruiz',
              phone: '+34600111222',
              date_of_birth: '2022-02-02'
            }
          ],
          total: 1,
          page: 1,
          page_size: 10
        }
      }
      return { data: [], total: 0, page: 1, page_size: 10 }
    }
    if (url.endsWith('/legal-guardian')) {
      return { data: null }
    }
    return { data: [] }
  })
}

async function mountModal(propsOverride: Record<string, unknown> = {}) {
  const wrapper = await mountSuspended(FamilyWindowModal, {
    props: {
      open: true,
      originPatient,
      ...propsOverride
    } as never,
    global: {
      stubs: {
        UModal: {
          props: ['open'],
          template: '<div v-if="open" data-test="family-modal"><slot name="body" /><slot name="footer" /><slot /></div>'
        },
        NuxtLink: {
          props: ['to'],
          template: '<a :href="to"><slot /></a>'
        }
      }
    }
  })
  await flushPromises()
  return wrapper
}

describe('FamilyWindowModal (FD)', () => {
  beforeEach(() => {
    apiGet.mockReset()
    apiPost.mockReset()
    apiPut.mockReset()
    canMock.mockReset()
    canMock.mockReturnValue(true)
    ensureLoadedMock.mockReset()
    ensureLoadedMock.mockResolvedValue(undefined)
    publishMock.mockReset()
    activeModulesRef.value = [
      { name: 'patients', navigation: [] },
      { name: 'patients_clinical', navigation: [] },
      { name: 'patient_relationships', navigation: [] }
    ]
    setupDefaultGets()
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('never auto-selects suggestions or derived siblings on open', async () => {
    const wrapper = await mountModal()
    // Move to step 2 (Hijos)
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()

    const selected = wrapper.findAll('[data-test="family-selected-child"]')
    expect(selected).toHaveLength(1)
    expect(selected[0]!.text()).toContain('Lucía Vega Ruiz')

    const suggestions = wrapper.findAll('[data-test="family-suggestion-item"]')
    expect(suggestions.length).toBeGreaterThanOrEqual(2)
  })

  it('never offers the adult of step 1 as a child, not even when she is found by name', async () => {
    const baseGet = apiGet.getMockImplementation()!
    apiGet.mockImplementation(async (url: string, opts?: { query?: Record<string, string> }) => {
      const res = await baseGet(url, opts)
      if (url === '/api/v1/patients_clinical/patients/child-origin/family') {
        res.data.current_guardian.matched_patient_id = null
      }
      if (url.startsWith('/api/v1/patients') && (opts?.query?.search || '').toLowerCase().includes('elena')) {
        return {
          data: [
            { id: 'mother-as-patient', first_name: 'Elena', last_name: 'Vega', phone: '+34600111222', date_of_birth: '1985-04-01' },
            { id: 'homonym-minor', first_name: 'Elena', last_name: 'Vega', phone: '+34600111222', date_of_birth: '2015-06-01' }
          ],
          total: 2,
          page: 1,
          page_size: 10
        }
      }
      return res
    })
    const wrapper = await mountModal()
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()
    await wrapper.find('input[data-test="family-child-search-input"]').setValue('Elena')
    await new Promise(resolve => setTimeout(resolve, 400))
    await flushPromises()

    const offered = wrapper.findAll('button').filter(b => b.text().includes('Elena Vega'))
    // Only the minor with the same name can be offered; the adult (born 1985) cannot.
    expect(offered).toHaveLength(1)
    await offered[0]!.trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-test="family-adult-as-child"]').exists()).toBe(false)
  })

  it('warns, without forbidding, when a selected child is an adult', async () => {
    const baseGet = apiGet.getMockImplementation()!
    apiGet.mockImplementation(async (url: string, opts?: { query?: Record<string, string> }) => {
      if (url.startsWith('/api/v1/patients') && !url.includes('/patients_clinical') && (opts?.query?.search || '').toLowerCase().includes('pablo')) {
        return {
          data: [{ id: 'older-brother', first_name: 'Pablo', last_name: 'Vega Ruiz', phone: '+34600999888', date_of_birth: '2000-01-01' }],
          total: 1,
          page: 1,
          page_size: 10
        }
      }
      return baseGet(url, opts)
    })
    const wrapper = await mountModal()
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()
    await wrapper.find('input[data-test="family-child-search-input"]').setValue('Pablo')
    await new Promise(resolve => setTimeout(resolve, 400))
    await flushPromises()
    await wrapper.findAll('button').find(b => b.text().includes('Pablo Vega Ruiz'))!.trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-test="family-adult-age-warning"]').exists()).toBe(true)
    expect(wrapper.find('[data-test="family-step-next"]').attributes('disabled')).toBeUndefined()
  })

  it('hides + New child button when user lacks patients.write permission', async () => {
    canMock.mockImplementation((perm: string) => perm !== 'patients.write')
    const wrapper = await mountModal()
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-test="family-new-child-toggle"]').exists()).toBe(false)
  })

  it('adds a new child without copying DNI/notes, cancels without calling POST, and saves on confirm', async () => {
    apiPost.mockImplementation(async (url: string) => {
      if (url === '/api/v1/patients') {
        return { data: { id: 'created-child-1', first_name: 'Nora', last_name: 'Vega Ruiz' } }
      }
      if (url === '/api/v1/patients_clinical/legal-guardians/apply') {
        return {
          data: {
            results: [
              { patient_id: 'child-origin', status: 'same', existing_guardian_name: null },
              { patient_id: 'created-child-1', status: 'applied', existing_guardian_name: null }
            ],
            applied_count: 1,
            same_count: 1,
            skipped_count: 0,
            not_found_count: 0
          }
        }
      }
      if (url === '/api/v1/patient_relationships/relationships/family') {
        return {
          data: {
            created: [],
            existing: [],
            rejected: [],
            created_count: 3,
            existing_count: 0,
            rejected_count: 0
          }
        }
      }
      throw new Error(`Unexpected POST ${url}`)
    })
    apiPut.mockResolvedValue({ data: {} })

    // First test cancel: add new child draft then cancel -> no POST
    const wrapperCancel = await mountModal()
    await wrapperCancel.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()
    await wrapperCancel.find('[data-test="family-new-child-toggle"]').trigger('click')
    await wrapperCancel.find('input[data-test="new-child-first-name"]').setValue('Nora')
    await wrapperCancel.find('[data-test="new-child-confirm-add"]').trigger('click')
    await flushPromises()
    await wrapperCancel.find('[data-test="family-cancel"]').trigger('click')
    expect(apiPost).not.toHaveBeenCalled()

    // Now full save flow
    const wrapper = await mountModal()
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()
    await wrapper.find('[data-test="family-new-child-toggle"]').trigger('click')
    await wrapper.find('input[data-test="new-child-first-name"]').setValue('Nora')
    await wrapper.find('[data-test="new-child-confirm-add"]').trigger('click')
    await flushPromises()

    // Advance to step 3 (Options) -> step 4 (Summary)
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()

    // Summary shows new child count
    const summaryText = wrapper.find('[data-test="family-summary"]').text()
    expect(summaryText).toContain('patients.family.summary.newChildren')

    // Click Save
    await wrapper.find('[data-test="family-save"]').trigger('click')
    await flushPromises()

    const createCall = apiPost.mock.calls.find(c => c[0] === '/api/v1/patients')
    expect(createCall).toBeTruthy()
    expect(createCall![1]).toMatchObject({
      first_name: 'Nora',
      last_name: 'Vega Ruiz',
      phone: '+34600111222',
      email: 'familia.vega@example.com'
    })
    expect(createCall![1]).not.toHaveProperty('national_id')
    expect(createCall![1]).not.toHaveProperty('notes')
  })

  it('warns about similar existing patients before adding a new child', async () => {
    const wrapper = await mountModal()
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()

    await wrapper.find('[data-test="family-new-child-toggle"]').trigger('click')
    await wrapper.find('input[data-test="new-child-first-name"]').setValue('Hugo')
    await wrapper.find('[data-test="new-child-confirm-add"]').trigger('click')
    await flushPromises()

    const warning = wrapper.find('[data-test="new-child-similar-warning"]')
    expect(warning.exists()).toBe(true)
    expect(warning.text()).toContain('Hugo Vega Ruiz')
  })

  it('does not duplicate a newly created child when retrying after step B fails', async () => {
    let relCalls = 0
    apiPost.mockImplementation(async (url: string) => {
      if (url === '/api/v1/patients') {
        return { data: { id: 'created-child-retry', first_name: 'Nora', last_name: 'Vega Ruiz' } }
      }
      if (url === '/api/v1/patients_clinical/legal-guardians/apply') {
        return {
          data: {
            results: [
              { patient_id: 'child-origin', status: 'same', existing_guardian_name: null },
              { patient_id: 'created-child-retry', status: 'applied', existing_guardian_name: null }
            ],
            applied_count: 1,
            same_count: 1,
            skipped_count: 0,
            not_found_count: 0
          }
        }
      }
      if (url === '/api/v1/patient_relationships/relationships/family') {
        relCalls++
        if (relCalls === 1) throw new Error('Temporary network error')
        return {
          data: {
            created: [],
            existing: [],
            rejected: [],
            created_count: 3,
            existing_count: 0,
            rejected_count: 0
          }
        }
      }
      throw new Error(`Unexpected POST ${url}`)
    })
    apiPut.mockResolvedValue({ data: {} })

    const wrapper = await mountModal()
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()
    await wrapper.find('[data-test="family-new-child-toggle"]').trigger('click')
    await wrapper.find('input[data-test="new-child-first-name"]').setValue('Nora')
    await wrapper.find('[data-test="new-child-confirm-add"]').trigger('click')
    await flushPromises()
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()

    await wrapper.find('[data-test="family-save"]').trigger('click')
    await flushPromises()

    // Step B failed -> retry button visible
    const retryBtn = wrapper.find('[data-test="family-retry-relationships"]')
    expect(retryBtn.exists()).toBe(true)

    await retryBtn.trigger('click')
    await flushPromises()

    const patientCreates = apiPost.mock.calls.filter(c => c[0] === '/api/v1/patients')
    const guardianApplies = apiPost.mock.calls.filter(c => c[0] === '/api/v1/patients_clinical/legal-guardians/apply')
    const relPosts = apiPost.mock.calls.filter(c => c[0] === '/api/v1/patient_relationships/relationships/family')

    expect(patientCreates).toHaveLength(1)
    expect(guardianApplies).toHaveLength(1)
    expect(relPosts).toHaveLength(2)
  })

  it('hides relationship options and shows info line when patient_relationships module is not installed', async () => {
    activeModulesRef.value = [
      { name: 'patients', navigation: [] },
      { name: 'patients_clinical', navigation: [] }
    ]
    const wrapper = await mountModal()
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-test="family-relationships-inactive"]').exists()).toBe(true)
    expect(wrapper.find('[data-test="family-option-siblings"]').exists()).toBe(false)
    expect(wrapper.find('[data-test="family-option-parent"]').exists()).toBe(false)
  })

  it('computes exact summary counts including guardian apply, skipped other guardian, sibling pairs and parent links', async () => {
    const wrapper = await mountModal()
    // Step 2: add all 3 suggestions (1 same guardian, 1 no guardian, 1 other guardian)
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()

    const addButtons = wrapper.findAll('[data-test="family-add-suggestion"]')
    for (const btn of addButtons) {
      await btn.trigger('click')
    }
    await flushPromises()

    // Step 3 -> Step 4
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await wrapper.find('[data-test="family-step-next"]').trigger('click')
    await flushPromises()

    const summary = wrapper.find('[data-test="family-summary"]')
    expect(summary.exists()).toBe(true)
    // 4 children selected:
    // - origin (same guardian), derived (same guardian), sugg-phone (no guardian -> 1 apply), other-guardian (has other -> 1 skipped)
    // - 4 children -> 6 sibling pairs, 4 parent links
    expect(summary.text()).toContain('"count":1') // guardian to 1 record
    expect(summary.text()).toContain('"count":6') // 6 sibling pairs
    expect(summary.text()).toContain('"count":4') // 4 parent links
  })
})
