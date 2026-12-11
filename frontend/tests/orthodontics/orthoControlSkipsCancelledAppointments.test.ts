import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import OrthoCaseSheet from '../../module_layers/orthodontics/frontend/components/OrthoCaseSheet.vue'

// #1537: the "new control" form's appointment picker lists the patient's
// upcoming appointments by date and time only. The agenda returns every
// status, so a cancelled or no-show visit showed up as a "next
// appointment" that will never happen, indistinguishable from a real one.

const granted = new Set<string>([
  'orthodontics.cases.read',
  'orthodontics.controls.write',
  'agenda.appointments.read'
])
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.has(p),
  canAny: (...ps: string[]) => ps.some(p => granted.has(p)),
  isAdmin: ref(false)
}))
const apiGet = vi.hoisted(() => vi.fn())
mockNuxtImport('useApi', () => () => ({ get: apiGet, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))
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
  appliance_type: 'fixed',
  status: 'active',
  start_date: '2020-01-15',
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
const settings = { clinic_id: 'c', wires: [], procedures: [] }

const DAY = 24 * 3600 * 1000
const at = (days: number) => new Date(Date.now() + days * DAY).toISOString()
const upcoming = [
  { id: 'appt-cancelled', start_time: at(7), status: 'cancelled' },
  { id: 'appt-noshow', start_time: at(8), status: 'no_show' },
  { id: 'appt-scheduled', start_time: at(14), status: 'scheduled' },
  { id: 'appt-confirmed', start_time: at(21), status: 'confirmed' }
]
apiGet.mockImplementation(async (url: string) => {
  if (url === '/api/v1/orthodontics/cases/case-1') return { data: orthoCase }
  if (url === '/api/v1/orthodontics/settings') return { data: settings }
  if (url === '/api/v1/agenda/appointments') return { data: upcoming, total: upcoming.length }
  return { data: [] }
})

vi.stubGlobal('useOrthodontics', () => ({
  getCase: vi.fn(async () => orthoCase),
  listControls: vi.fn(async () => []),
  getSettings: vi.fn(async () => settings),
  changeStatus: vi.fn(),
  registerControl: vi.fn(),
  linkPlan: vi.fn(),
  unlinkPlan: vi.fn(),
  generateSchedule: vi.fn(),
  getInstallments: vi.fn()
}))
afterAll(() => vi.unstubAllGlobals())

describe('OrthoCaseSheet control form skips cancelled appointments (#1537)', () => {
  it('offers only appointments that can still happen', async () => {
    const wrapper = await mountSuspended(OrthoCaseSheet, {
      props: { caseId: 'case-1' },
      global: {
        stubs: {
          UModal: { props: ['open'], template: '<div v-if="open"><slot name="body" /></div>' },
          USelect: { props: ['items'], template: '<div data-testid="appt-select">{{ JSON.stringify(items) }}</div>' }
        }
      }
    })
    await flushPromises()
    const button = wrapper.findAll('button').find(b => b.text().includes('orthodontics.control.new'))
    expect(button).toBeTruthy()
    await button!.trigger('click')
    await flushPromises()

    const select = wrapper.find('[data-testid="appt-select"]')
    expect(select.exists()).toBe(true)
    const values = (JSON.parse(select.text()) as { value: string | null }[]).map(i => i.value)
    expect(values).toEqual([null, 'appt-scheduled', 'appt-confirmed'])
  })
})
