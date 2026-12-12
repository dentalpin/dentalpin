import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import UnconfirmedPanel from '#module-layers/agenda/frontend/components/home/UnconfirmedPanel.vue'
import TodayAppointmentsTile from '#module-layers/agenda/frontend/components/home/TodayAppointmentsTile.vue'
import { useHomeAgenda } from '../../../backend/app/modules/agenda/frontend/composables/useHomeAgenda'

/**
 * #1561: the home widgets share their rows through useState, which
 * survives client-side navigation. They only fetched on mount while the
 * "loaded" flag was false and relied on onActivated to refresh, but no
 * page sits in <KeepAlive>, so after the first visit Home kept showing
 * the first load of the session. Leaving Home unmounts the widget;
 * coming back mounts it again and must refetch, keeping the cached rows
 * on screen (no skeleton) until the new response lands.
 */
const { get, server } = vi.hoisted(() => ({
  get: vi.fn(),
  server: { tomorrow: [] as unknown[], today: [] as unknown[] }
}))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string, p?: Record<string, unknown>) => (p ? `${key} ${JSON.stringify(p)}` : key), locale: ref('en') }))
// CI's frontend-test runs without module layers: provide the layer
// composables. With layers registered the real ones are auto-imported.
vi.stubGlobal('useHomeAgenda', useHomeAgenda)
vi.stubGlobal('useAppointments', () => ({ transition: vi.fn() }))

function appt(id: string, name: string, start: string) {
  return {
    id,
    status: 'scheduled',
    start_time: start,
    end_time: start,
    patient: { first_name: name, last_name: 'Test' },
    professional: null,
    cabinet: null
  }
}

function deferred<T>() {
  let resolve!: (v: T) => void
  const promise = new Promise<T>((r) => {
    resolve = r
  })
  return { promise, resolve }
}

const respond = (rows: unknown[]) => Promise.resolve({ data: rows, total: rows.length })

beforeEach(() => {
  get.mockReset()
  get.mockImplementation((url: string) =>
    respond(url.includes('status=scheduled') ? server.tomorrow : server.today)
  )
})

describe('home agenda widgets after leaving Home and coming back (#1561)', () => {
  it('Unconfirmed panel drops an appointment confirmed elsewhere', async () => {
    server.tomorrow = [appt('a1', 'Alice', '2099-01-01T10:00:00')]
    const first = await mountSuspended(UnconfirmedPanel)
    await flushPromises()
    expect(first.text()).toContain('Alice')
    first.unmount() // the user goes to the agenda and confirms Alice

    const pending = deferred<{ data: unknown[], total: number }>()
    get.mockImplementationOnce(() => pending.promise)
    const second = await mountSuspended(UnconfirmedPanel) // back on Home
    // Refetching, but the cached row stays on screen: no skeleton flash.
    expect(get).toHaveBeenCalledTimes(2)
    expect(second.text()).toContain('Alice')

    pending.resolve({ data: [], total: 0 })
    await flushPromises()
    expect(second.text()).not.toContain('Alice')
  })

  it('Today tile shows appointments booked since the first visit', async () => {
    const start = '2099-01-01T10:00:00'
    server.today = [appt('t1', 'Bob', start)]
    const first = await mountSuspended(TodayAppointmentsTile)
    await flushPromises()
    expect(first.find('.text-display').text()).toBe('1')
    first.unmount()

    server.today = [appt('t1', 'Bob', start), appt('t2', 'Carol', start), appt('t3', 'Dan', start)]
    const second = await mountSuspended(TodayAppointmentsTile)
    await flushPromises()
    expect(get).toHaveBeenCalledTimes(2)
    expect(second.find('.text-display').text()).toBe('3')
  })

  it('widgets mounting together share one request', async () => {
    const pending = deferred<{ data: unknown[], total: number }>()
    get.mockImplementationOnce(() => pending.promise)
    const a = await mountSuspended(TodayAppointmentsTile)
    const b = await mountSuspended(TodayAppointmentsTile) // first still in flight
    expect(get).toHaveBeenCalledTimes(1)
    pending.resolve({ data: [], total: 0 })
    await flushPromises()
    expect(b.find('.text-display').text()).toBe('0')
    a.unmount()
    b.unmount()
  })
})
