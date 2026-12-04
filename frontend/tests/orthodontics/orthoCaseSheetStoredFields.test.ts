import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import OrthoCaseSheet from '../../module_layers/orthodontics/frontend/components/OrthoCaseSheet.vue'

// #1426: the case sheet must show what the forms store - the case's
// professional, its diagnosis notes and the latest status note, and on
// each control the aligner number and the "other" procedures.

const granted = vi.hoisted(() => ({ value: new Set<string>(['orthodontics.cases.read', 'agenda.appointments.read']) }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (...ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))
// With module layers linked the real useOrthodontics is auto-imported and
// goes through useApi; without them (CI) the global stub below answers.
// Both paths read the same fixtures.
const apiGet = vi.hoisted(() => vi.fn())
mockNuxtImport('useApi', () => () => ({ get: apiGet, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))
// Layer locales are not loaded in the test app: echo the key.
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  te: () => false,
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))
const fetchProfessionals = vi.hoisted(() => vi.fn(async () => {}))
mockNuxtImport('useProfessionals', () => () => ({
  professionals: ref([{ id: 'prof-1', first_name: 'Ana', last_name: 'Ortiz' }]),
  fetchProfessionals,
  getProfessionalById: (id: string) => (id === 'prof-1' ? { id: 'prof-1', first_name: 'Ana', last_name: 'Ortiz' } : undefined),
  getProfessionalFullName: (p: { first_name: string, last_name: string }) => `${p.first_name} ${p.last_name}`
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
  professional_id: 'prof-1',
  appliance_type: 'aligners',
  status: 'paused',
  start_date: '2026-01-15',
  estimated_months: null,
  diagnosis_notes: 'Class II div 1, overjet 7 mm',
  current_upper_wire: null,
  current_lower_wire: null,
  finished_at: null,
  reopened_at: null,
  status_note: 'Patient abroad until March',
  control_count: 1,
  last_control_at: null,
  next_due: null,
  treatment_plan_id: null,
  plan_close_suggested: false
}
const control = {
  id: 'ctl-1',
  clinic_id: 'c',
  case_id: 'case-1',
  performed_at: '2026-02-15',
  performed_by: null,
  upper_wire: null,
  lower_wire: null,
  procedures: [],
  procedures_other: 'IPR 0.2 mm 13-14',
  aligner_number: 7,
  hygiene: null,
  notes: null,
  next_control_weeks: null,
  next_due: null
}

apiGet.mockImplementation(async (url: string) => {
  if (url === '/api/v1/orthodontics/cases/case-1') return { data: orthoCase }
  if (url === '/api/v1/orthodontics/cases/case-1/controls') return { data: [control] }
  if (url === '/api/v1/orthodontics/settings') return { data: { clinic_id: 'c', wires: [], procedures: [] } }
  return { data: [] }
})

// CI's frontend-test registers no module layers, so the layer composable
// is not auto-imported there: provide it as a global.
vi.stubGlobal('useOrthodontics', () => ({
  getCase: vi.fn(async () => orthoCase),
  listControls: vi.fn(async () => [control]),
  getSettings: vi.fn(async () => ({ clinic_id: 'c', wires: [], procedures: [] })),
  changeStatus: vi.fn(),
  registerControl: vi.fn(),
  linkPlan: vi.fn(),
  unlinkPlan: vi.fn(),
  generateSchedule: vi.fn(),
  getInstallments: vi.fn()
}))
afterAll(() => vi.unstubAllGlobals())

async function mountSheet() {
  const wrapper = await mountSuspended(OrthoCaseSheet, {
    props: { caseId: 'case-1' },
    global: { stubs: { UModal: true } }
  })
  await flushPromises()
  return wrapper
}

describe('OrthoCaseSheet shows the stored case and control fields (#1426)', () => {
  it('shows the professional, the diagnosis notes and the status note', async () => {
    const text = (await mountSheet()).text()
    expect(text).toContain('Ana Ortiz')
    expect(text).toContain('Class II div 1, overjet 7 mm')
    expect(text).toContain('Patient abroad until March')
  })

  it('shows the aligner number and the other procedures on each control', async () => {
    const wrapper = await mountSheet()
    const card = wrapper.find('[data-testid="ortho-control-ctl-1"]')
    expect(card.exists()).toBe(true)
    expect(card.text()).toContain('orthodontics.control.alignerNumber: 7')
    expect(card.text()).toContain('IPR 0.2 mm 13-14')
  })

  it('does not load professionals without agenda read', async () => {
    fetchProfessionals.mockClear()
    granted.value = new Set(['orthodontics.cases.read'])
    const text = (await mountSheet()).text()
    expect(fetchProfessionals).not.toHaveBeenCalled()
    expect(text).toContain('Class II div 1, overjet 7 mm')
  })
})
