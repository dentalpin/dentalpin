import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import DaySheetPage from '../../module_layers/agenda/frontend/pages/appointments/day-sheet.vue'

interface Deferred<T> {
  promise: Promise<T>
  resolve: (value: T) => void
}

function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((r) => {
    resolve = r
  })
  return { promise, resolve }
}

const get = vi.fn()
mockNuxtImport('useApi', () => () => ({ get, raw: vi.fn() }))
mockNuxtImport('useClinic', () => () => ({ currentClinic: ref({ timezone: 'Europe/Madrid' }) }))
mockNuxtImport('useProfessionals', () => () => ({
  professionals: ref([]),
  fetchProfessionals: vi.fn(async () => {})
}))

function makeSheet(day: string, name: string) {
  return {
    data: {
      date: day,
      fields: [],
      show_treatment: true,
      print_recorded: false,
      professionals: [
        {
          professional_id: 'p1',
          name,
          appointment_count: 1,
          rows: []
        }
      ]
    }
  }
}

beforeEach(() => {
  get.mockReset()
})

describe('day-sheet page', () => {
  it('handles an empty date input without throwing RangeError', async () => {
    get.mockImplementation(async (path: string) => {
      if (path.endsWith('/fields')) return { data: [] }
      return makeSheet('2027-01-04', 'Dr. Example')
    })
    const wrapper = await mountSuspended(DaySheetPage)
    await flushPromises()
    try {
      const dateInput = wrapper.get('input[type="date"]')
      await dateInput.setValue('')
      await flushPromises()
      expect(wrapper.text()).toContain('Dr. Example')
    } finally {
      wrapper.unmount()
    }
  })

  it('ignores a late response from an earlier day after rapid day changes', async () => {
    const firstDay = deferred<ReturnType<typeof makeSheet>>()
    const secondDay = deferred<ReturnType<typeof makeSheet>>()
    let dayCall = 0
    get.mockImplementation((path: string) => {
      if (path.endsWith('/fields')) return Promise.resolve({ data: [] })
      dayCall += 1
      return dayCall === 1 ? firstDay.promise : secondDay.promise
    })

    const wrapper = await mountSuspended(DaySheetPage)
    try {
      const dateInput = wrapper.get('input[type="date"]')
      await dateInput.setValue('2027-01-05')
      // Second request resolves first.
      secondDay.resolve(makeSheet('2027-01-05', 'Dr. Newer'))
      await flushPromises()
      expect(wrapper.text()).toContain('Dr. Newer')

      // First (stale) request arrives late and must not overwrite Dr. Newer.
      firstDay.resolve(makeSheet('2027-01-04', 'Dr. Stale'))
      await flushPromises()
      expect(wrapper.text()).toContain('Dr. Newer')
      expect(wrapper.text()).not.toContain('Dr. Stale')
    } finally {
      wrapper.unmount()
    }
  })
})
