import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import AppointmentsPage from '../../module_layers/agenda/frontend/pages/appointments/index.vue'
import { useAppointments } from '../../module_layers/agenda/frontend/composables/useAppointments'

// #1899: the agenda drew the clinic's wall-clock but fetched the browser's
// day (`toISOString()` of a browser-local midnight) and opened on the
// browser's today. With the browser in a different zone from the clinic,
// part of the shown day was never fetched and looked free.

const { get, clinic, mobile } = vi.hoisted(() => ({
  get: vi.fn(),
  clinic: { tz: 'America/New_York' },
  mobile: { v: true }
}))

mockNuxtImport('useApi', () => () => ({
  get,
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  del: vi.fn(),
  raw: vi.fn().mockRejectedValue({ statusCode: 404 })
}))
mockNuxtImport('useClinicState', () => () => ({ currentClinic: ref({ timezone: clinic.tz, cabinets: [] }) }))
mockNuxtImport('useClinic', () => () => ({
  currentClinic: ref({ timezone: clinic.tz, cabinets: [] }),
  cabinets: ref([]),
  slotDuration: ref(15)
}))
mockNuxtImport('useBreakpoint', () => () => ({ isMobile: ref(mobile.v) }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useProfessionals', () => () => ({
  professionals: ref([]),
  fetchProfessionals: vi.fn(),
  getProfessionalColor: () => '#000'
}))

const originalTz = process.env.TZ

beforeEach(() => {
  get.mockReset()
  get.mockResolvedValue({ data: [], total: 0 })
  // Layer composables: absent in CI's frontend-test (no module layers).
  vi.stubGlobal('useAppointmentNotesIndicator', () => ({ fetchFor: vi.fn() }))
  vi.stubGlobal('useAppointments', useAppointments)
  vi.stubGlobal('useCompletionFollowup', () => ({ pending: ref(null), open: vi.fn(), close: vi.fn() }))
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  process.env.TZ = originalTz
})

async function initialWindow(browserTz: string, clinicTz: string, now: string, isMobile: boolean) {
  process.env.TZ = browserTz
  clinic.tz = clinicTz
  mobile.v = isMobile
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(now))
  await mountSuspended(AppointmentsPage, { shallow: true })
  await flushPromises()
  const calls = get.mock.calls
    .map(([url]) => url as string)
    .filter(url => url.startsWith('/api/v1/agenda/appointments?'))
  expect(calls).toHaveLength(1)
  const q = new URLSearchParams(calls[0]!.split('?')[1])
  return { start: q.get('start_date'), end: q.get('end_date') }
}

describe('agenda fetch window is the clinic day (#1899)', () => {
  it('browser ahead of the clinic, clinic evening: the day view asks for the clinic\'s today', async () => {
    // 23:30Z = 18:30 Sat 26 Dec in New York, 00:30 Sun 27 Dec in Madrid.
    const w = await initialWindow('Europe/Madrid', 'America/New_York', '2026-12-26T23:30:00Z', true)
    expect(w).toEqual({ start: '2026-12-26T00:00:00.000', end: '2026-12-26T23:59:59.999' })
  })

  it('browser far ahead of the clinic, clinic morning: the whole clinic day is fetched', async () => {
    // 09:00Z = 10:00 in Madrid, 18:00 in Tokyo, same calendar day.
    const w = await initialWindow('Asia/Tokyo', 'Europe/Madrid', '2026-12-26T09:00:00Z', true)
    expect(w).toEqual({ start: '2026-12-26T00:00:00.000', end: '2026-12-26T23:59:59.999' })
  })

  it('week view asks for the clinic\'s Monday to Sunday', async () => {
    const w = await initialWindow('Europe/Madrid', 'America/New_York', '2026-12-26T23:30:00Z', false)
    expect(w).toEqual({ start: '2026-12-21T00:00:00.000', end: '2026-12-27T23:59:59.999' })
  })

  it('browser behind the clinic, past the clinic\'s midnight: opens on the clinic\'s today', async () => {
    // 23:30Z = 00:30 Sun 27 Dec in Madrid, 18:30 Sat 26 Dec in New York.
    const w = await initialWindow('America/New_York', 'Europe/Madrid', '2026-12-26T23:30:00Z', true)
    expect(w).toEqual({ start: '2026-12-27T00:00:00.000', end: '2026-12-27T23:59:59.999' })
  })
})
