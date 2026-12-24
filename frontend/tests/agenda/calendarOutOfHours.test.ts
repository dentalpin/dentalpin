import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AppointmentCalendar from '../../module_layers/agenda/frontend/components/clinical/AppointmentCalendar.vue'
import AppointmentDailyView from '../../module_layers/agenda/frontend/components/clinical/AppointmentDailyView.vue'

// #1644: the week and day grids were sized to opening hours only, and an
// appointment booked outside them ("Create anyway") was drawn above the
// first row or below the last. The grid now widens to cover it.

const DAYS = ['07', '08', '09', '10', '11', '12', '13'].map(d => `2026-12-${d}`)

// Clinic open 09:00-18:00 every day, closed the rest of the day.
const ranges = DAYS.flatMap(day => [
  { start: `${day}T00:00:00+01:00`, end: `${day}T09:00:00+01:00`, state: 'clinic_closed', professional_id: null, reason: null },
  { start: `${day}T09:00:00+01:00`, end: `${day}T18:00:00+01:00`, state: 'open', professional_id: null, reason: null },
  { start: `${day}T18:00:00+01:00`, end: `${day}T23:59:59+01:00`, state: 'clinic_closed', professional_id: null, reason: null }
])

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({
  get,
  post: vi.fn(async () => ({ data: [] })),
  patch: vi.fn(),
  put: vi.fn(),
  del: vi.fn(),
  raw: vi.fn(async (url: string) => ({ ok: true, status: 200, json: async () => get(url) }))
}))

beforeEach(() => {
  get.mockImplementation(async (url: string) => url.includes('/schedules/availability')
    ? { data: { timezone: 'Europe/Madrid', ranges } }
    : { data: [] })
  // CI's frontend-test registers no module layers, so these stubs stand in
  // for the layer composables there; they answer what the real ones derive
  // from the availability above (closed slots on a whole-day grid). Locally
  // the real composables run on top of the mocked useApi.
  vi.stubGlobal('useAppointmentNotesIndicator', () => ({ has: () => false }))
  vi.stubGlobal('useCalendarBounds', () => ({ compute: async () => ({ startHour: 9, endHour: 18 }) }))
  vi.stubGlobal('useBlockedSegments', () => ({
    compute: async (args: { professionals?: Array<{ id: string }> }) =>
      (args.professionals?.map(p => p.id) ?? [null]).flatMap(professionalId => DAYS.flatMap(dateKey => [
        { dateKey, professionalId, startSlot: 0, endSlot: 36, state: 'clinic_closed', reason: null },
        { dateKey, professionalId, startSlot: 72, endSlot: 95.93333333333334, state: 'clinic_closed', reason: null }
      ])),
    rangesToSegments: () => []
  }))
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(800)
})

afterEach(() => {
  vi.restoreAllMocks()
})

function apt(id: string, start: string, end: string) {
  return {
    id,
    clinic_id: 'c1',
    patient_id: 'p1',
    professional_id: 'u1',
    cabinet: null,
    start_time: `2026-12-09T${start}:00+01:00`,
    end_time: `2026-12-09T${end}:00+01:00`,
    status: 'scheduled',
    treatments: [],
    patient: { id: 'p1', first_name: 'Ana', last_name: id }
  }
}

const views = [
  ['week', AppointmentCalendar, { currentWeekStart: new Date('2026-12-07T00:00:00') }, ['2026-12-09']],
  ['day', AppointmentDailyView, {
    currentDate: new Date('2026-12-09T00:00:00'),
    professionals: [{ id: 'u1', first_name: 'Pat', last_name: 'Pro', color: '#000000' }]
  }, ['u1']]
] as const

async function mount(Comp: unknown, props: Record<string, unknown>, appointments: unknown[]) {
  const wrapper = await mountSuspended(Comp as typeof AppointmentCalendar, { props: { ...props, appointments } })
  await flushPromises()
  await new Promise(r => setTimeout(r, 20))
  await flushPromises()
  return wrapper
}

type Wrapper = Awaited<ReturnType<typeof mount>>

const rows = (w: Wrapper) => w.findAll('[data-testid="agenda-time-row"]')
const hourLabels = (w: Wrapper) => w
  .findAll('[data-testid="agenda-gutter-label"]')
  .map(s => s.text())
  .filter(text => /^\d{2}:00$/.test(text))
const topOf = (w: Wrapper, id: string) => w.findAll('.group.absolute').find(el => el.text().includes(id))?.attributes('style')?.match(/top: (-?[\d.]+)px/)?.[1]

describe('appointments outside opening hours stay on the grid (#1644)', () => {
  for (const [name, Comp, props, moveTarget] of views) {
    it(`${name} view: the grid widens to the earliest start and the latest end`, async () => {
      const w = await mount(Comp, props, [apt('early', '08:00', '08:30'), apt('inside', '10:00', '10:30'), apt('late', '19:00', '19:30')])
      const slot = (w.vm as unknown as { getSlotHeight: () => number }).getSlotHeight()

      // 08:00-20:00: twelve hours of four rows, labelled from 08:00 to 19:00.
      expect(rows(w)).toHaveLength(48)
      expect(hourLabels(w)[0]).toBe('08:00')
      expect(hourLabels(w).at(-1)).toBe('19:00')

      expect(topOf(w, 'early')).toBe('0')
      expect(topOf(w, 'inside')).toBe(String(8 * slot))
      expect(topOf(w, 'late')).toBe(String(44 * slot))

      // Closed time keeps its overlay on the widened grid: 08-09 and 18-20.
      const blocked = w.findAll('.schedules-blocked').map(el => el.attributes('style'))
      expect(blocked).toContain(`top: 0px; height: ${4 * slot}px;`)
      expect(blocked).toContain(`top: ${40 * slot}px; height: ${8 * slot}px;`)

      // Clicking the first row creates at 08:00.
      await rows(w)[0]!.findAll('.cursor-cell')[name === 'week' ? 2 : 0]!.trigger('mousedown')
      document.dispatchEvent(new MouseEvent('mouseup'))
      expect(w.emitted('slot-click')?.[0]?.[1]).toBe('08:00')

      // Dragging the 19:00 visit one row down lands at 19:15, not clamped to closing.
      const vm = w.vm as unknown as { startDrag: (a: unknown, e: unknown, t: 'move') => void }
      vm.startDrag(apt('late', '19:00', '19:30'), { clientX: 0, clientY: 100, preventDefault() {}, stopPropagation() {} }, 'move')
      document.dispatchEvent(new MouseEvent('mousemove', { clientX: 0, clientY: 100 + slot }))
      document.dispatchEvent(new MouseEvent('mouseup'))
      await flushPromises()
      expect(w.emitted('appointment-move')?.[0]).toEqual(['late', moveTarget[0], '19:15', '19:45'])
    })

    it(`${name} view: without out-of-hours appointments the grid keeps the opening hours`, async () => {
      const w = await mount(Comp, props, [apt('inside', '10:00', '10:30'), { ...apt('gone', '07:00', '07:30'), status: 'cancelled' }])
      expect(rows(w)).toHaveLength(36)
      expect(hourLabels(w)[0]).toBe('09:00')
      expect(hourLabels(w).at(-1)).toBe('17:00')
    })
  }
})
