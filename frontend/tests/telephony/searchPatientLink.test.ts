import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CallsPage from '#module-layers/telephony/frontend/pages/calls/index.vue'
import PatientListPage from '#module-layers/patients/frontend/pages/patients/index.vue'
import callPopPlugin from '#module-layers/telephony/frontend/plugins/callPop.client'

// #1670: "Search patient" for an unknown caller linked to `/patients?phone=…`,
// but the patients list only reads its own filter keys (`q`, `status`, …)
// from the URL, so it opened unfiltered. Both links (calls page banner and
// screen-pop toast) must open the list searched for the caller's number.

const NUMBER = '+34600112233'
const ACTIVE_CALL = {
  id: 'call-1', status: 'ringing', direction: 'inbound', from_number: NUMBER,
  to_number: '+34910000000', patient_id: null, patient_name: null,
  started_at: '2026-12-01T10:00:00Z', duration_seconds: null
}

const { get, navigate, toastAdd, route } = vi.hoisted(() => ({
  get: vi.fn(), navigate: vi.fn(), toastAdd: vi.fn(),
  route: { path: '/', query: {} as Record<string, string> }
}))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useAuth', () => () => ({ user: { value: { id: 'u1' } } }))
mockNuxtImport('useToast', () => () => ({ add: toastAdd }))
mockNuxtImport('navigateTo', () => navigate)
// useListQuery reads the filters from useRoute().query; opening a link = setting it.
mockNuxtImport('useRoute', () => () => route)

beforeEach(() => {
  get.mockReset()
  route.path = '/'
  route.query = {}
  navigate.mockReset()
  toastAdd.mockReset()
  get.mockImplementation(async (url: string) => {
    const u = String(url)
    if (u === '/api/v1/telephony/status') return { data: { active: true } }
    if (u === '/api/v1/telephony/calls/active') return { data: [ACTIVE_CALL] }
    if (u === '/api/v1/telephony/calls') return { data: [], total: 0, page: 1, page_size: 20 }
    return { data: [], total: 0, page: 1, page_size: 20 }
  })
})

afterEach(() => {
  vi.useRealTimers()
})

/** The /api/v1/patients request the patients list makes when opened at `link`. */
async function patientListRequestFor(link: string): Promise<URLSearchParams> {
  get.mockClear()
  const url = new URL(link, 'http://clinic.test')
  route.path = url.pathname
  route.query = Object.fromEntries(url.searchParams)
  const page = await mountSuspended(PatientListPage, { shallow: true })
  await flushPromises()
  const call = get.mock.calls.map(([u]) => String(u)).find(u => u.startsWith('/api/v1/patients?'))
  page.unmount()
  expect(call, 'patients list request').toBeDefined()
  return new URLSearchParams(call!.split('?')[1])
}

describe('search patient link for an unknown caller (#1670)', () => {
  it('calls page banner opens the patient list searched for the number', async () => {
    const wrapper = await mountSuspended(CallsPage)
    await flushPromises()
    const button = wrapper.findAllComponents({ name: 'UButton' })
      .find(b => String(b.props('to') ?? '').startsWith('/patients'))
    expect(button, 'search patient button').toBeDefined()
    const link = String(button!.props('to'))
    wrapper.unmount()

    expect((await patientListRequestFor(link)).get('search')).toBe(NUMBER)
  })

  it('screen-pop toast opens the patient list searched for the number', async () => {
    vi.useFakeTimers()
    const nuxtApp = { $i18n: { t: (k: string) => k }, hook: vi.fn() }
    ;(callPopPlugin as unknown as (app: unknown) => void)(nuxtApp)
    await vi.advanceTimersByTimeAsync(15000)
    vi.useRealTimers()

    expect(toastAdd).toHaveBeenCalledTimes(1)
    const action = toastAdd.mock.calls[0]![0].actions[0]
    action.onClick()
    expect(navigate).toHaveBeenCalledTimes(1)
    const link = String(navigate.mock.calls[0]![0])

    expect((await patientListRequestFor(link)).get('search')).toBe(NUMBER)
  })
})
