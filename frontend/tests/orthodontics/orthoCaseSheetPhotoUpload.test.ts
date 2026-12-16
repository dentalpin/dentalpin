import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import OrthoCaseSheet from '../../module_layers/orthodontics/frontend/components/OrthoCaseSheet.vue'

// #1648: the photo upload on the case sheet posted only `file` and
// `media_kind`; the media route requires `title`, and a photo needs a
// `media_category`, so every upload was refused (422, then 400).

mockNuxtImport('usePermissions', () => () => ({
  can: () => true,
  canAny: () => true,
  isAdmin: ref(false)
}))
const apiGet = vi.hoisted(() => vi.fn())
const apiPost = vi.hoisted(() => vi.fn())
mockNuxtImport('useApi', () => () => ({ get: apiGet, post: apiPost, put: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  te: () => false,
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))
mockNuxtImport('useProfessionals', () => () => ({
  professionals: ref([]),
  fetchProfessionals: vi.fn(async () => {}),
  getProfessionalById: () => undefined,
  getProfessionalFullName: () => ''
}))
vi.mock('~~/app/composables/useModules', () => ({
  useModules: () => ({ ensureLoaded: async () => {} }),
  useActiveModulesState: () => ref([])
}))

const orthoCase = {
  id: 'case-1',
  clinic_id: 'c',
  patient_id: 'p-1',
  patient_name: null,
  professional_id: null,
  appliance_type: 'brackets_metal',
  status: 'active',
  start_date: '2026-01-15',
  estimated_months: null,
  diagnosis_notes: null,
  current_upper_wire: null,
  current_lower_wire: null,
  finished_at: null,
  reopened_at: null,
  status_note: null,
  control_count: 0,
  last_control_at: null,
  next_due: null,
  treatment_plan_id: null,
  plan_close_suggested: false
}

apiGet.mockImplementation(async (url: string) => {
  if (url === '/api/v1/orthodontics/cases/case-1') return { data: orthoCase }
  if (url === '/api/v1/orthodontics/settings') return { data: { clinic_id: 'c', wires: [], procedures: [] } }
  return { data: [] }
})
apiPost.mockImplementation(async (url: string) => {
  if (url === '/api/v1/media/patients/p-1/photos') return { data: { id: 'doc-1' } }
  return { data: {} }
})

// CI's frontend-test registers no module layers: provide the layer
// composable as a global.
vi.stubGlobal('useOrthodontics', () => ({
  getCase: vi.fn(async () => orthoCase),
  listControls: vi.fn(async () => []),
  getSettings: vi.fn(async () => ({ clinic_id: 'c', wires: [], procedures: [] })),
  changeStatus: vi.fn(),
  registerControl: vi.fn(),
  linkPlan: vi.fn(),
  unlinkPlan: vi.fn(),
  generateSchedule: vi.fn(),
  getInstallments: vi.fn(async () => null)
}))
afterAll(() => vi.unstubAllGlobals())

describe('OrthoCaseSheet photo upload (#1648)', () => {
  it('sends title and media_category, then attaches the photo to the case', async () => {
    const wrapper = await mountSuspended(OrthoCaseSheet, {
      props: { caseId: 'case-1' },
      global: { stubs: { UModal: true } }
    })
    await flushPromises()
    const input = wrapper.find('input[type="file"]')
    expect(input.exists()).toBe(true)

    const file = new File(['png'], 'smile.front.png', { type: 'image/png' })
    Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
    await input.trigger('change')
    await flushPromises()

    const upload = apiPost.mock.calls.find(c => c[0] === '/api/v1/media/patients/p-1/photos')
    expect(upload).toBeDefined()
    const form = upload![1] as FormData
    expect(form.get('file')).toBeInstanceOf(File)
    expect(form.get('media_kind')).toBe('photo')
    expect(form.get('title')).toBe('smile.front')
    expect(form.get('media_category')).toBe('clinical')

    expect(apiPost).toHaveBeenCalledWith('/api/v1/media/attachments', {
      document_id: 'doc-1',
      owner_type: 'ortho_case',
      owner_id: 'case-1'
    })
  })
})
