import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AppointmentCalendar from '../../module_layers/agenda/frontend/components/clinical/AppointmentCalendar.vue'
import AppointmentDailyView from '../../module_layers/agenda/frontend/components/clinical/AppointmentDailyView.vue'

// #1531: dragging an appointment to another time sent an end time rebuilt
// from its height in 15-minute slots, so a 20-minute visit came back as
// 15 minutes and a 10-minute one as 15. A move must keep the duration;
// only a resize changes it.

const { get } = vi.hoisted(() => ({ get: vi.fn(async () => ({ data: [] })) }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(async () => ({ data: [] })), patch: vi.fn(), put: vi.fn(), del: vi.fn(), raw: vi.fn() }))

beforeEach(() => {
  // CI's frontend-test registers no module layers, so the layer
  // composables these views auto-import are absent there. Locally the
  // real ones run on top of the mocked useApi.
  vi.stubGlobal('useAppointmentNotesIndicator', () => ({ has: () => false }))
  vi.stubGlobal('useCalendarBounds', () => ({ compute: async () => ({ startHour: 8, endHour: 21 }) }))
  vi.stubGlobal('useBlockedSegments', () => ({ compute: async () => [] }))
  // jsdom lays nothing out; the week view divides the horizontal drag by
  // the column width, and 0 / 0 would pick no day at all.
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(800)
})

afterEach(() => {
  vi.restoreAllMocks()
})

function apt(start: string, end: string) {
  return {
    id: 'a1',
    clinic_id: 'c1',
    patient_id: 'p1',
    professional_id: 'u1',
    cabinet: null,
    start_time: `2026-12-09T${start}:00+01:00`,
    end_time: `2026-12-09T${end}:00+01:00`,
    status: 'scheduled',
    treatments: [],
    patient: { id: 'p1', first_name: 'Ana', last_name: 'Alpha' }
  }
}

type DragVm = {
  startDrag: (a: unknown, e: unknown, t: 'move' | 'resize') => void
  getSlotHeight: () => number
}

async function drag(
  Comp: unknown,
  props: Record<string, unknown>,
  appointment: ReturnType<typeof apt>,
  type: 'move' | 'resize',
  slots: number
) {
  const wrapper = await mountSuspended(Comp as typeof AppointmentCalendar, { props: { ...props, appointments: [appointment] } })
  await flushPromises()
  const vm = wrapper.vm as unknown as DragVm
  const h = vm.getSlotHeight()
  vm.startDrag(appointment, { clientX: 0, clientY: 100, preventDefault() {}, stopPropagation() {} }, type)
  document.dispatchEvent(new MouseEvent('mousemove', { clientX: 0, clientY: 100 + slots * h }))
  document.dispatchEvent(new MouseEvent('mouseup'))
  await flushPromises()
  return wrapper
}

const week = { currentWeekStart: new Date('2026-12-07T00:00:00') }
const day = {
  currentDate: new Date('2026-12-09T00:00:00'),
  professionals: [{ id: 'u1', first_name: 'Pat', last_name: 'Pro', color: '#000000' }]
}

const cases: Array<[string, string, string, string]> = [
  // original start, original end, expected new start, expected new end (one hour later)
  ['10:00', '10:20', '11:00', '11:20'],
  ['10:00', '10:50', '11:00', '11:50'],
  ['10:00', '10:10', '11:00', '11:10'],
  ['10:00', '10:45', '11:00', '11:45']
]

describe('drag-move keeps the appointment duration (#1531)', () => {
  for (const [start, end, newStart, newEnd] of cases) {
    it(`week view: ${start}-${end} moved one hour later ends at ${newEnd}`, async () => {
      const wrapper = await drag(AppointmentCalendar, week, apt(start, end), 'move', 4)
      expect(wrapper.emitted('appointment-move')?.[0]).toEqual(['a1', '2026-12-09', newStart, newEnd])
    })

    it(`day view: ${start}-${end} moved one hour later ends at ${newEnd}`, async () => {
      const wrapper = await drag(AppointmentDailyView, day, apt(start, end), 'move', 4)
      expect(wrapper.emitted('appointment-move')?.[0]).toEqual(['a1', 'u1', newStart, newEnd])
    })
  }

  it('a move to the bottom of the grid keeps the whole visit inside it', async () => {
    // Grid ends at 21:00. The 50-minute visit is drawn 3 slots tall, but it
    // needs 4, so the latest start is 20:00, not 20:15 (which would end 21:05).
    const weekMove = await drag(AppointmentCalendar, week, apt('10:00', '10:50'), 'move', 100)
    expect(weekMove.emitted('appointment-move')?.[0]).toEqual(['a1', '2026-12-09', '20:00', '20:50'])
    const dayMove = await drag(AppointmentDailyView, day, apt('10:00', '10:50'), 'move', 100)
    expect(dayMove.emitted('appointment-move')?.[0]).toEqual(['a1', 'u1', '20:00', '20:50'])
  })

  it('resize still snaps the new end to the 15-minute grid', async () => {
    const weekResize = await drag(AppointmentCalendar, week, apt('10:00', '10:20'), 'resize', 2)
    expect(weekResize.emitted('appointment-resize')?.[0]).toEqual(['a1', '10:45'])
    const dayResize = await drag(AppointmentDailyView, day, apt('10:00', '10:20'), 'resize', 2)
    expect(dayResize.emitted('appointment-resize')?.[0]).toEqual(['a1', '10:45'])
  })
})
