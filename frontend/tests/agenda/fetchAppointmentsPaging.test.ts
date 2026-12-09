import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { useAppointments } from '../../module_layers/agenda/frontend/composables/useAppointments'

// #1502: the week view loaded one page of 500 (the endpoint's max
// page_size) and ignored `total`, so a busy week lost every appointment
// after the 500th and those slots looked free.

const { get } = vi.hoisted(() => ({ get: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))

const apt = (n: number) => ({ id: `apt-${n}`, start_time: `2027-01-04T08:00:00Z`, status: 'scheduled' })

/** Serve `count` appointments the way the endpoint pages them. */
function serve(count: number) {
  get.mockImplementation(async (path: string) => {
    const params = new URL(path, 'http://x').searchParams
    const page = Number(params.get('page') ?? '1')
    const size = Math.min(Number(params.get('page_size') ?? '100'), 500)
    const all = Array.from({ length: count }, (_, i) => apt(i))
    return { data: all.slice((page - 1) * size, page * size), total: count, page, page_size: size }
  })
}

async function runInSetup<T>(fn: () => T): Promise<T> {
  let captured!: T
  await mountSuspended(defineComponent({
    setup() {
      captured = fn()
      return () => h('div')
    }
  }))
  return captured
}

const monday = new Date('2027-01-04T00:00:00Z')
const sunday = new Date('2027-01-10T23:59:59.999Z')

beforeEach(() => {
  get.mockReset()
  // Layer composable: absent in CI's frontend-test (no module layers).
  vi.stubGlobal('useAppointmentNotesIndicator', () => ({ fetchFor: vi.fn() }))
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('useAppointments.fetchAppointments paging (#1502)', () => {
  it('loads every appointment of a week that holds more than 500', async () => {
    serve(1201)
    const { fetchAppointments, appointments } = await runInSetup(() => useAppointments())

    const list = await fetchAppointments(monday, sunday)

    expect(list).toHaveLength(1201)
    expect(appointments.value).toHaveLength(1201)
    expect(appointments.value.at(-1)?.id).toBe('apt-1200')
    expect(get).toHaveBeenCalledTimes(3)
  })

  it('stops after one request when the first page holds everything', async () => {
    serve(3)
    const { fetchAppointments } = await runInSetup(() => useAppointments())

    expect(await fetchAppointments(monday, sunday)).toHaveLength(3)
    expect(get).toHaveBeenCalledTimes(1)
  })

  it('stops at the page bound when total keeps claiming more', async () => {
    get.mockImplementation(async (path: string) => {
      const page = Number(new URL(path, 'http://x').searchParams.get('page'))
      return { data: Array.from({ length: 500 }, (_, i) => apt(page * 500 + i)), total: 1_000_000 }
    })
    const { fetchAppointments } = await runInSetup(() => useAppointments())

    await fetchAppointments(monday, sunday)
    expect(get).toHaveBeenCalledTimes(20)
  })
})
