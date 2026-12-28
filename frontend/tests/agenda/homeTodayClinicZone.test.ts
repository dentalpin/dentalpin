import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { useHomeAgenda } from '../../../backend/app/modules/agenda/frontend/composables/useHomeAgenda'

/**
 * #1893: the Home "today" fetch built the browser's local midnight and
 * sent it as a UTC instant, so with the device and the clinic in
 * different zones the tiles covered a window shifted by the offset
 * (mostly tomorrow, or missing the afternoon) while "To confirm
 * tomorrow" already used the clinic's day. Both must ask for the
 * clinic's calendar day as wall-clock bounds.
 */
const { get, raw, clinic } = vi.hoisted(() => ({
  get: vi.fn(),
  raw: vi.fn(),
  clinic: { tz: 'America/New_York' }
}))

mockNuxtImport('useApi', () => () => ({ get, raw }))
mockNuxtImport('useClinicState', () => () => ({ currentClinic: ref({ timezone: clinic.tz }) }))

const originalTz = process.env.TZ

afterEach(() => {
  process.env.TZ = originalTz
  vi.useRealTimers()
})

async function requestedWindows(browserTz: string, clinicTz: string, nowIso: string) {
  process.env.TZ = browserTz
  clinic.tz = clinicTz
  get.mockReset()
  raw.mockReset()
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(nowIso))
  raw.mockRejectedValue({ statusCode: 404 })
  get.mockResolvedValue({ data: [], total: 0 })
  let agenda!: ReturnType<typeof useHomeAgenda>
  await mountSuspended(defineComponent({
    setup() {
      agenda = useHomeAgenda()
      return () => h('div')
    }
  }))
  await agenda.fetchToday()
  await agenda.fetchTomorrowUnconfirmed()
  const [today, tomorrow] = get.mock.calls.map((c) => {
    const q = new URLSearchParams((c[0] as string).split('?')[1])
    return { start: q.get('start_date'), end: q.get('end_date') }
  })
  return { today, tomorrow }
}

describe('Home agenda "today" is the clinic\'s day (#1893)', () => {
  it.each([
    // Browser ahead of the clinic: clinic 18:30 Dec 26, browser 00:30 Dec 27.
    ['Europe/Madrid', 'America/New_York', '2026-12-26T23:30:00Z', '2026-12-26'],
    // Browser ahead by 8h: clinic 10:00 Dec 26, browser 18:00 Dec 26.
    ['Asia/Tokyo', 'Europe/Madrid', '2026-12-26T09:00:00Z', '2026-12-26'],
    // Browser behind the clinic: clinic 01:00 Dec 27, browser 19:00 Dec 26.
    ['America/New_York', 'Europe/Madrid', '2026-12-27T00:00:00Z', '2026-12-27']
  ])('browser %s, clinic %s at %s asks for clinic day %s', async (browserTz, clinicTz, now, day) => {
    const { today, tomorrow } = await requestedWindows(browserTz, clinicTz, now)
    expect(today).toEqual({ start: `${day}T00:00:00`, end: `${day}T23:59:59.999999` })
    // The two panels no longer overlap: tomorrow starts after today ends.
    expect(tomorrow!.start! > today!.end!).toBe(true)
  })
})
