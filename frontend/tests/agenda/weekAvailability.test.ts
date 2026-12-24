import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AppointmentCalendar from '../../module_layers/agenda/frontend/components/clinical/AppointmentCalendar.vue'
import AppointmentMobileDaySummary from '../../module_layers/agenda/frontend/components/clinical/AppointmentMobileDaySummary.vue'
import { useWeekAvailability } from '../../module_layers/agenda/frontend/composables/useWeekAvailability'
import { useBlockedSegments } from '../../module_layers/agenda/frontend/composables/useBlockedSegments'

const { raw } = vi.hoisted(() => ({ raw: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ raw }))
const people = [
  { id: 'one', first_name: 'Alex', last_name: 'Example', color: '#123456' },
  { id: 'two', first_name: 'Sam', last_name: 'Example', color: '#654321' }
]
const week = new Date('2026-05-04T00:00:00')
function range(day: string, start: string, end: string, state = 'open') {
  return { start: `${day}T${start}:00+02:00`, end: `${day}T${end}:00+02:00`, state, professional_id: 'one', reason: null }
}
function response(ranges: unknown[], ok = true) {
  return { ok, json: async () => ({ data: { timezone: 'Europe/Madrid', ranges } }) }
}
beforeEach(() => {
  raw.mockReset()
  raw.mockImplementation(async (url: string) => {
    if (url.includes('professional_id=one')) return response([
      range('2026-05-04', '00:00', '09:00', 'professional_off'),
      range('2026-05-04', '09:00', '12:00'),
      range('2026-05-06', '14:00', '18:00'),
      range('2026-05-05', '00:00', '23:59', 'professional_off')
    ])
    if (url.includes('professional_id=two')) return response([range('2026-05-04', '10:00', '11:00')])
    return response([])
  })
  vi.stubGlobal('useAppointmentNotesIndicator', () => ({ has: () => false }))
  vi.stubGlobal('useBlockedSegments', useBlockedSegments)
  vi.stubGlobal('useCalendarBounds', () => ({ compute: async () => ({ startHour: 8, endHour: 21 }) }))
})
describe('weekly availability', () => {
  it('groups the week and reuses requests when filters change', async () => {
    const { load } = useWeekAvailability()
    const first = await load(week, people)
    expect(first.chips['2026-05-04']?.map(c => c.times)).toEqual(['09:00–12:00', '10:00–11:00'])
    expect(first.chips['2026-05-05']).toBeUndefined()
    expect(first.chips['2026-05-06']?.[0]?.name).toBe('Alex Example')
    await load(week, [people[0]!])
    expect(raw).toHaveBeenCalledTimes(2)
  })
  it('renders open days and shades the selected professional', async () => {
    const wrapper = await mountSuspended(AppointmentCalendar, { props: {
      appointments: [], currentWeekStart: week, professionals: people,
      visibleProfessionals: [people[0]!], singleProfessionalFilter: true
    } })
    await flushPromises()
    expect(wrapper.text()).toContain('Alex Example 09:00–12:00')
    expect(wrapper.text()).toContain('Alex Example 14:00–18:00')
    expect(wrapper.findAll('.schedules-blocked')).toHaveLength(2)
    wrapper.unmount()
  })
  it('silently omits labels when availability is inaccessible', async () => {
    raw.mockResolvedValue(response([], false))
    const result = await useWeekAvailability().load(week, people)
    expect(result.chips).toEqual({})
    expect(raw).toHaveBeenCalledTimes(2)
  })
})

describe('multiple professionals', () => {
  it('shows both labels while retaining clinic-only shading', async () => {
    const wrapper = await mountSuspended(AppointmentCalendar, { props: {
      appointments: [], currentWeekStart: week, professionals: people,
      visibleProfessionals: people, singleProfessionalFilter: false
    } })
    await flushPromises()
    expect(wrapper.text()).toContain('Alex Example 09:00–12:00')
    expect(wrapper.text()).toContain('Sam Example 10:00–11:00')
    expect(wrapper.findAll('.schedules-blocked')).toHaveLength(0)
    expect(raw.mock.calls.filter(([url]) => url.includes('professional_id='))).toHaveLength(2)
    wrapper.unmount()
  })
})

it('shows the same availability in the mobile summary', async () => {
  const wrapper = await mountSuspended(AppointmentMobileDaySummary, { props: {
    resourceKind: 'professional', resourceId: 'one', professionals: people, cabinets: [],
    availabilityChips: [{ id: 'one', name: 'Alex Example', color: '#123456', times: '09:00–12:00' }],
    summary: { totalFreeMin: 0, nextFreeStart: null, nextFreeDurationMin: null, qualifyingGapsCount: 0 }, minDurationMin: 20
  } })
  expect(wrapper.text()).toContain('Alex Example 09:00–12:00')
  wrapper.unmount()
})
