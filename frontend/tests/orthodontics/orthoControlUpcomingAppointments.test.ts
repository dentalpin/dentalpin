import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import OrthoCaseSheet from '../../module_layers/orthodontics/frontend/components/OrthoCaseSheet.vue'

// #1504: the "new control" form offers the patient's next appointment.
// It must ask the agenda for upcoming appointments only: the endpoint
// pages at 100, oldest first, so a patient with 100+ past visits never
// had the next one on the page the form read.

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
const nextVisit = { id: 'appt-next', start_time: new Date(Date.now() + 14 * DAY).toISOString() }
// The agenda endpoint as the patient with 100 past visits sees it:
// a page of 100, oldest first, filtered by start_date when given.
const pastVisits = Array.from({ length: 100 }, (_, i) => ({
  id: `appt-${i}`,
  start_time: new Date(Date.now() - (100 - i) * 21 * DAY).toISOString()
}))
apiGet.mockImplementation(async (url: string, opts?: { query?: Record<string, string> }) => {
  if (url === '/api/v1/orthodontics/cases/case-1') return { data: orthoCase }
  if (url === '/api/v1/orthodontics/settings') return { data: settings }
  if (url === '/api/v1/agenda/appointments') {
    const from = opts?.query?.start_date
    const all = [...pastVisits, nextVisit]
    const rows = from ? all.filter(a => new Date(a.start_time) >= new Date(from)) : all
    return { data: rows.slice(0, 100), total: rows.length }
  }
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

describe('OrthoCaseSheet control form offers the next appointment (#1504)', () => {
  it('requests upcoming appointments only, so the next visit is on the first page', async () => {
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
    const before = Date.now()
    const button = wrapper.findAll('button').find(b => b.text().includes('orthodontics.control.new'))
    expect(button).toBeTruthy()
    await button!.trigger('click')
    await flushPromises()

    const select = wrapper.find('[data-testid="appt-select"]')
    expect(select.exists()).toBe(true)
    expect(select.text()).toContain('appt-next')

    const call = apiGet.mock.calls.find(c => c[0] === '/api/v1/agenda/appointments')
    expect(call).toBeTruthy()
    const query = call![1].query
    expect(query.patient_id).toBe('p-1')
    expect(query.start_date).toBeTruthy()
    // An absolute instant (not a clinic-local wall time), taken at open time.
    expect(query.start_date).toMatch(/Z$/)
    expect(Math.abs(new Date(query.start_date).getTime() - before)).toBeLessThan(5000)
  })
})
