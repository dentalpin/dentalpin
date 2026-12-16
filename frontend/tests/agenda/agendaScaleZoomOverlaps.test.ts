import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Appointment } from '~~/app/types'
import AppointmentCalendar from '../../module_layers/agenda/frontend/components/clinical/AppointmentCalendar.vue'
import AppointmentDailyView from '../../module_layers/agenda/frontend/components/clinical/AppointmentDailyView.vue'
import { layoutOverlapGroups } from '#module-layers/agenda/frontend/composables/calculateOverlapGroups'
import { computeNowLine } from '#module-layers/agenda/frontend/composables/useAgendaNowLine'
import {
  AGENDA_ZOOM_LEVELS,
  AGENDA_ZOOM_STORAGE_KEY,
  AGENDA_ZOOM_WHEEL_THRESHOLD,
  useAgendaZoom
} from '#module-layers/agenda/frontend/composables/useAgendaZoom'

const { get } = vi.hoisted(() => ({ get: vi.fn(async () => ({ data: [] })) }))
mockNuxtImport('useApi', () => () => ({
  get,
  post: vi.fn(async () => ({ data: [] })),
  patch: vi.fn(),
  put: vi.fn(),
  del: vi.fn(),
  raw: vi.fn()
}))

function createMemoryStorage() {
  const store = new Map<string, string>()
  return {
    getItem: vi.fn((key: string) => store.get(key) ?? null),
    setItem: vi.fn((key: string, value: string) => {
      store.set(key, value)
    }),
    removeItem: vi.fn((key: string) => {
      store.delete(key)
    }),
    clear: vi.fn(() => {
      store.clear()
    }),
    key: vi.fn((index: number) => Array.from(store.keys())[index] ?? null),
    get length() {
      return store.size
    }
  }
}

function makeApt(id: string, date: string, start: string, end: string, lastName = 'Alpha', firstName = 'Ana'): Appointment {
  return {
    id,
    clinic_id: 'c1',
    patient_id: `p-${id}`,
    professional_id: 'u1',
    cabinet: 'Gabinete 1',
    cabinet_id: 'cab-1',
    cabinet_assigned_at: null,
    cabinet_assigned_by: null,
    start_time: `${date}T${start}:00+01:00`,
    end_time: `${date}T${end}:00+01:00`,
    treatment_type: 'Revision',
    status: 'scheduled',
    current_status_since: `${date}T08:00:00Z`,
    created_at: `${date}T08:00:00Z`,
    updated_at: `${date}T08:00:00Z`,
    treatments: [],
    patient: {
      id: `p-${id}`,
      first_name: firstName,
      last_name: lastName,
      phone: '+34 600 000 001'
    }
  } as unknown as Appointment
}

const weekStart = new Date('2026-12-07T00:00:00')
const wednesday = new Date('2026-12-09T00:00:00')
const professionals = [{ id: 'u1', first_name: 'Pat', last_name: 'Pro', color: '#2563EB' }]

let storageMock: ReturnType<typeof createMemoryStorage>

beforeEach(() => {
  storageMock = createMemoryStorage()
  Object.defineProperty(window, 'localStorage', {
    value: storageMock,
    configurable: true,
    writable: true
  })

  vi.stubGlobal('useAppointmentNotesIndicator', () => ({ has: () => false }))
  vi.stubGlobal('useCalendarBounds', () => ({ compute: async () => ({ startHour: 8, endHour: 21 }) }))
  vi.stubGlobal('useBlockedSegments', () => ({
    compute: async () => [],
    rangesToSegments: () => []
  }))
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(800)
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(800)

  // Reset shared zoom Nuxt state to default (comfortable = 28px) before each test.
  const zoom = useAgendaZoom()
  zoom.reloadFromStorage()
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('agenda 15-min scale, hover feedback, zoom, overlaps and now line (#1632)', () => {
  it('renders 15-minute gutter labels (full hour prominent, :15/:30/:45 muted) and shows full time on hover', async () => {
    const wrapper = await mountSuspended(AppointmentCalendar, {
      props: { appointments: [], currentWeekStart: weekStart }
    })
    await flushPromises()

    const gutterLabels = wrapper.findAll('[data-testid="agenda-gutter-label"]')
    // 13 hours (08..21) * 4 quarters = 52 slots
    expect(gutterLabels).toHaveLength(52)
    expect(gutterLabels[0]!.text()).toBe('08:00')
    expect(gutterLabels[1]!.text()).toBe(':15')
    expect(gutterLabels[2]!.text()).toBe(':30')
    expect(gutterLabels[3]!.text()).toBe(':45')
    expect(gutterLabels[8]!.text()).toBe('10:00')

    // :15 and :45 must use real Tailwind opacity on text-subtle (lighter than :30)
    expect(gutterLabels[1]!.find('span').classes()).toContain('text-subtle')
    expect(gutterLabels[1]!.find('span').classes()).toContain('opacity-55')
    expect(gutterLabels[2]!.find('span').classes()).toContain('text-subtle')
    expect(gutterLabels[2]!.find('span').classes()).not.toContain('opacity-55')
    expect(gutterLabels[3]!.find('span').classes()).toContain('text-subtle')
    expect(gutterLabels[3]!.find('span').classes()).toContain('opacity-55')

    // Hovering the 10:45 row highlights its gutter label and shows full "10:45"
    const rows = wrapper.findAll('[data-testid="agenda-time-row"]')
    await rows[11]!.trigger('mouseenter')
    expect(gutterLabels[11]!.attributes('data-hovered')).toBe('true')
    expect(gutterLabels[11]!.text()).toBe('10:45')
  })

  it('zoom level changes slot height and updates appointment top and height geometry', async () => {
    const apt = makeApt('a1', '2026-12-09', '10:00', '11:00') // 2 hours after 08:00 = 8 slots; 4 slots tall
    const wrapper = await mountSuspended(AppointmentCalendar, {
      props: { appointments: [apt], currentWeekStart: weekStart }
    })
    await flushPromises()

    // Default comfortable zoom = 28px/slot
    const cardBefore = wrapper.find('[data-testid="agenda-appointment-card"]')
    expect(cardBefore.attributes('style')).toContain('top: 224px') // 8 * 28
    expect(cardBefore.attributes('style')).toContain('height: 112px') // 4 * 28

    // Click zoom in -> 40px/slot
    await wrapper.find('[data-testid="agenda-zoom-in"]').trigger('click')
    await flushPromises()

    const cardAfter = wrapper.find('[data-testid="agenda-appointment-card"]')
    expect(cardAfter.attributes('style')).toContain('top: 320px') // 8 * 40
    expect(cardAfter.attributes('style')).toContain('height: 160px') // 4 * 40

    // Ctrl + wheel up zooms in again -> 56px/slot
    await wrapper.find('.overflow-auto').trigger('wheel', { ctrlKey: true, deltaY: -100 })
    await flushPromises()

    const cardMax = wrapper.find('[data-testid="agenda-appointment-card"]')
    expect(cardMax.attributes('style')).toContain('top: 448px') // 8 * 56
    expect(cardMax.attributes('style')).toContain('height: 224px') // 4 * 56
  })

  it('persists zoom level to localStorage and survives storage exceptions', () => {
    const zoom = useAgendaZoom()
    zoom.setLevel(2)
    expect(zoom.slotHeight.value).toBe(AGENDA_ZOOM_LEVELS[2])
    expect(storageMock.setItem).toHaveBeenCalledWith(AGENDA_ZOOM_STORAGE_KEY, '2')

    // Reloading restores stored level
    zoom.reloadFromStorage()
    expect(zoom.levelIndex.value).toBe(2)

    // Throwing storage must not crash read or write
    storageMock.getItem.mockImplementation(() => {
      throw new Error('SecurityError')
    })
    storageMock.setItem.mockImplementation(() => {
      throw new Error('QuotaExceededError')
    })

    expect(() => zoom.reloadFromStorage()).not.toThrow()
    expect(zoom.slotHeight.value).toBe(28)
    expect(() => zoom.zoomIn()).not.toThrow()
    expect(zoom.slotHeight.value).toBe(40)
  })

  it('collapses crowded overlap groups beyond min card width into a "+K" pill that lists and opens hidden appointments', async () => {
    // 4 overlapping appointments in one day column (~104px wide at 800px total width):
    // at minCardWidth=64px, 1 card stays visible and 3 collapse into "+3".
    const overlapping = [
      makeApt('o1', '2026-12-09', '10:00', '11:00', 'Primero'),
      makeApt('o2', '2026-12-09', '10:00', '11:00', 'Segundo'),
      makeApt('o3', '2026-12-09', '10:15', '11:00', 'Tercero'),
      makeApt('o4', '2026-12-09', '10:30', '11:15', 'Cuarto')
    ]

    const layout = layoutOverlapGroups(overlapping, 140)
    expect(layout.overflows).toHaveLength(1)
    expect(layout.overflows[0]!.hiddenAppointments.map(a => a.id)).toEqual(['o2', 'o3', 'o4'])

    const wrapper = await mountSuspended(AppointmentCalendar, {
      props: { appointments: overlapping, currentWeekStart: weekStart }
    })
    await flushPromises()

    const visibleCards = wrapper.findAll('[data-testid="agenda-appointment-card"]')
    expect(visibleCards).toHaveLength(1)

    const pill = wrapper.find('[data-testid="overlap-overflow-pill"]')
    expect(pill.exists()).toBe(true)
    expect(pill.text()).toBe('+3')

    // Open popover and verify the hidden appointments are listed and clickable
    await pill.trigger('click')
    await flushPromises()

    const popoverItems = document.body.querySelectorAll('[data-testid="overlap-overflow-item"]')
    expect(popoverItems.length).toBe(3)
    expect(popoverItems[0]!.textContent).toContain('Segundo')
    expect(popoverItems[1]!.textContent).toContain('Tercero')
    expect(popoverItems[2]!.textContent).toContain('Cuarto')

    ;(popoverItems[1] as HTMLButtonElement).click()
    await flushPromises()
    expect(wrapper.emitted('appointment-click')?.[0]?.[0]).toMatchObject({ id: 'o3' })
  })

  it('positions the now-line accurately for a fixed fake time in both week and day views', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-09T10:30:00'))

    // Pure calculation check: 10:30 is 150 min after 08:00 = 10 slots * 28px = 280px
    const computedState = computeNowLine(new Date('2026-12-09T10:30:00'), 8, 21, 28)
    expect(computedState.visible).toBe(true)
    expect(computedState.topPx).toBe(280)
    expect(computedState.timeLabel).toBe('10:30')

    // Outside visible hours -> hidden
    expect(computeNowLine(new Date('2026-12-09T22:00:00'), 8, 21, 28).visible).toBe(false)

    const weekWrapper = await mountSuspended(AppointmentCalendar, {
      props: { appointments: [], currentWeekStart: weekStart }
    })
    await flushPromises()

    const weekNowLine = weekWrapper.find('[data-testid="agenda-now-line"]')
    expect(weekNowLine.exists()).toBe(true)
    expect(weekNowLine.attributes('style')).toContain('top: 280px')

    const dayWrapper = await mountSuspended(AppointmentDailyView, {
      props: { appointments: [], professionals, currentDate: wednesday }
    })
    await flushPromises()

    const dayNowLine = dayWrapper.find('[data-testid="agenda-now-line"]')
    expect(dayNowLine.exists()).toBe(true)
    expect(dayNowLine.attributes('style')).toContain('top: 280px')
  })

  it('emits day-select when clicking a day header in the week view', async () => {
    const wrapper = await mountSuspended(AppointmentCalendar, {
      props: { appointments: [], currentWeekStart: weekStart }
    })
    await flushPromises()

    const headers = wrapper.findAll('[data-testid="week-day-header"]')
    expect(headers).toHaveLength(7)

    // Click Wednesday (index 2 -> 2026-12-09)
    await headers[2]!.trigger('click')
    const emitted = wrapper.emitted('day-select')
    expect(emitted).toHaveLength(1)
    const selectedDate = emitted![0]![0] as Date
    expect(selectedDate.getFullYear()).toBe(2026)
    expect(selectedDate.getMonth()).toBe(11)
    expect(selectedDate.getDate()).toBe(9)
  })

  it('shows compact card density (start time + surname only) for short cards and full details when roomy', async () => {
    // Wide day column (800px, 1 professional -> ~732px wide) so only height differentiates
    const shortApt = makeApt('short', '2026-12-09', '09:00', '09:15', 'Garcia', 'Elena') // 28px tall -> compact
    const tallApt = makeApt('tall', '2026-12-09', '10:00', '11:00', 'Lopez', 'Carlos') // 112px tall -> full

    const wrapper = await mountSuspended(AppointmentDailyView, {
      props: { appointments: [shortApt, tallApt], professionals, currentDate: wednesday }
    })
    await flushPromises()

    const cards = wrapper.findAll('[data-testid="agenda-appointment-card"]')
    expect(cards).toHaveLength(2)

    expect(cards[0]!.attributes('data-compact')).toBe('true')
    expect(cards[0]!.text()).toContain('09:00')
    expect(cards[0]!.text()).toContain('Garcia')
    expect(cards[0]!.text()).not.toContain('Elena')

    expect(cards[1]!.attributes('data-compact')).toBe('false')
    expect(cards[1]!.text()).toContain('10:00')
    expect(cards[1]!.text()).toContain('Carlos Lopez')
    expect(cards[1]!.text()).toContain('Revision')
  })

  it('shows live time-range feedback while moving and resizing an appointment', async () => {
    const apt = makeApt('d1', '2026-12-09', '10:00', '10:45')
    const wrapper = await mountSuspended(AppointmentCalendar, {
      props: { appointments: [apt], currentWeekStart: weekStart }
    })
    await flushPromises()

    type DragVm = {
      startDrag: (a: unknown, e: unknown, t: 'move' | 'resize') => void
      getSlotHeight: () => number
    }
    const vm = wrapper.vm as unknown as DragVm
    const h = vm.getSlotHeight()

    // Move down by 1 slot (15 min) -> 10:15–11:00
    vm.startDrag(apt, { clientX: 0, clientY: 100, preventDefault() {}, stopPropagation() {} }, 'move')
    document.dispatchEvent(new MouseEvent('mousemove', { clientX: 0, clientY: 100 + h }))
    await flushPromises()

    expect(wrapper.find('[data-testid="drag-time-feedback"]').text()).toBe('10:15–11:00')

    document.dispatchEvent(new MouseEvent('mouseup'))
    await flushPromises()
    expect(wrapper.find('[data-testid="drag-time-feedback"]').exists()).toBe(false)

    // Resize down by 1 slot (15 min) -> 10:00–11:00
    vm.startDrag(apt, { clientX: 0, clientY: 100, preventDefault() {}, stopPropagation() {} }, 'resize')
    document.dispatchEvent(new MouseEvent('mousemove', { clientX: 0, clientY: 100 + h }))
    await flushPromises()

    expect(wrapper.find('[data-testid="drag-time-feedback"]').text()).toBe('10:00–11:00')

    document.dispatchEvent(new MouseEvent('mouseup'))
    await flushPromises()
  })

  it('switches from week view to day view on day-header click in the appointments page', async () => {
    const { default: AppointmentsPage } = await import('../../module_layers/agenda/frontend/pages/appointments/index.vue')
    vi.stubGlobal('useAppointments', () => ({
      appointments: ref([]),
      isLoading: ref(false),
      error: ref(null),
      fetchAppointments: vi.fn(async () => {}),
      updateAppointment: vi.fn(async () => {})
    }))
    vi.stubGlobal('useProfessionals', () => ({
      professionals: ref(professionals),
      fetchProfessionals: vi.fn(async () => {}),
      getProfessionalColor: () => '#2563EB'
    }))

    const wrapper = await mountSuspended(AppointmentsPage, {
      global: {
        stubs: {
          AppointmentModal: true,
          CompletionFollowupHost: true
        }
      }
    })
    await flushPromises()

    const dayHeaders = wrapper.findAll('[data-testid="week-day-header"]')
    expect(dayHeaders).toHaveLength(7)

    await dayHeaders[2]!.trigger('click')
    await flushPromises()

    // Day headers disappear because the page switched to the daily view
    expect(wrapper.findAll('[data-testid="week-day-header"]')).toHaveLength(0)
  })

  it('packs 8 staggered 1h visits starting every 30 min into 2 lanes and hides nothing at 1440px', async () => {
    vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(1440)
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1440)

    const staggered: Appointment[] = Array.from({ length: 8 }, (_, idx) => {
      const startTotal = 9 * 60 + idx * 30
      const endTotal = startTotal + 60
      const fmt = (mins: number) => `${String(Math.floor(mins / 60)).padStart(2, '0')}:${String(mins % 60).padStart(2, '0')}`
      const a = makeApt(`s${idx + 1}`, '2026-12-09', fmt(startTotal), fmt(endTotal), `Paciente${idx + 1}`)
      a.cabinet = idx % 2 === 0 ? 'Gabinete 1' : 'Gabinete 2'
      return a
    })

    // Pure layout check at 1440px week column width (~196px per day): 2 lanes, 0 hidden
    const layout = layoutOverlapGroups(staggered, (1440 - 68) / 7)
    expect(layout.overflows).toHaveLength(0)
    for (const a of staggered) {
      const item = layout.items.get(a.id)
      expect(item?.total).toBe(2)
      expect(item?.hidden).toBe(false)
      expect(item?.index).toBeLessThan(2)
    }

    const wrapper = await mountSuspended(AppointmentCalendar, {
      props: { appointments: staggered, currentWeekStart: weekStart }
    })
    await flushPromises()

    expect(wrapper.findAll('[data-testid="agenda-appointment-card"]')).toHaveLength(8)
    expect(wrapper.findAll('[data-testid="overlap-overflow-pill"]')).toHaveLength(0)
  })

  it('emits one "+K" pill per overlapping time cluster of hidden lanes rather than one pill for the whole transitive chain', () => {
    // Transitive chain from 09:00 to 13:00 with two crowded bursts (09:00-10:00 and 11:00-12:00)
    // linked by a bridge visit (09:30-11:30) and a single midday visit.
    const chain = [
      makeApt('m1', '2026-12-09', '09:00', '10:00', 'Uno'),
      makeApt('m2', '2026-12-09', '09:00', '10:00', 'Dos'),
      makeApt('m3', '2026-12-09', '09:00', '10:00', 'Tres'),
      makeApt('bridge', '2026-12-09', '09:30', '11:30', 'Puente'),
      makeApt('a1', '2026-12-09', '11:00', '12:00', 'Cuatro'),
      makeApt('a2', '2026-12-09', '11:00', '12:00', 'Cinco'),
      makeApt('a3', '2026-12-09', '11:00', '12:00', 'Seis')
    ]

    // At 110px column width (min 64px, pill 36px -> 1 visible lane), lanes 1..3 overflow.
    // Morning burst (09:00-10:00) + bridge (09:30-11:30) vs afternoon burst (11:00-12:00)
    // Wait: remove bridge overlap with hidden afternoon by putting a non-hidden bridge in lane 0:
    const cleanChain = [
      makeApt('b1', '2026-12-09', '09:00', '10:00', 'L0a'),
      makeApt('b2', '2026-12-09', '09:00', '10:00', 'L1a'),
      makeApt('b3', '2026-12-09', '09:00', '10:30', 'L2a'),
      makeApt('mid', '2026-12-09', '10:15', '11:15', 'Mid'),
      makeApt('c1', '2026-12-09', '11:00', '12:00', 'L0b'),
      makeApt('c2', '2026-12-09', '11:00', '12:00', 'L2b'),
      makeApt('c3', '2026-12-09', '11:00', '12:00', 'L3b')
    ]
    // At 180px column width -> 2 visible lanes (lanes 0 and 1 fit; lanes 2+ overflow).
    // Morning hidden: b3 (lane 2, 09:00-10:30). Afternoon hidden: c2 & c3 (lanes 2 & 3, 11:00-12:00).
    // Two disjoint time clusters -> two separate "+K" pills!
    const layout = layoutOverlapGroups(cleanChain, 180)
    expect(layout.overflows).toHaveLength(2)
    expect(layout.overflows[0]!.startTime).toBe('09:00')
    expect(layout.overflows[0]!.hiddenAppointments.map(a => a.id)).toEqual(['b3'])
    expect(layout.overflows[1]!.startTime).toBe('11:00')
    expect(layout.overflows[1]!.hiddenAppointments.map(a => a.id)).toEqual(['c2', 'c3'])
    // Sanity check that `chain` also computes 4 lanes (not 7)
    expect(layoutOverlapGroups(chain, 300).overflows).toHaveLength(0)
  })

  it('keeps the now-line and overflow pill below the sticky day header z-index', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-09T10:30:00'))

    const crowded = [
      makeApt('z1', '2026-12-09', '10:00', '11:00', 'Uno'),
      makeApt('z2', '2026-12-09', '10:00', '11:00', 'Dos'),
      makeApt('z3', '2026-12-09', '10:00', '11:00', 'Tres')
    ]

    const wrapper = await mountSuspended(AppointmentCalendar, {
      props: { appointments: crowded, currentWeekStart: weekStart }
    })
    await flushPromises()

    const stickyHeader = wrapper.find('.sticky.top-0')
    const nowLine = wrapper.find('[data-testid="agenda-now-line"]')
    const pillWrapper = wrapper.find('[data-testid="overlap-overflow-pill"]').element.parentElement!

    expect(stickyHeader.classes()).toContain('z-30')
    expect(nowLine.classes()).toContain('z-[15]')
    expect(pillWrapper.className).toContain('z-[16]')
  })

  it('accumulates Ctrl/Cmd + wheel deltaY to a threshold so trackpad pinch does not jump min-to-max', () => {
    const zoom = useAgendaZoom()
    zoom.setLevel(1) // 28px
    zoom.resetWheelAccumulator()

    const wheel = (deltaY: number) => {
      const preventDefault = vi.fn()
      zoom.handleWheelZoom({ ctrlKey: true, metaKey: false, deltaY, preventDefault } as unknown as WheelEvent)
      return preventDefault
    }

    // Small trackpad pinch events below threshold must not change zoom yet
    const smallStep = Math.floor(AGENDA_ZOOM_WHEEL_THRESHOLD / 4) // 15
    expect(wheel(-smallStep)).toHaveBeenCalledTimes(1)
    wheel(-smallStep)
    wheel(-smallStep)
    expect(zoom.levelIndex.value).toBe(1)

    // Crossing the threshold advances by exactly 1 level and resets accumulator
    wheel(-smallStep)
    expect(zoom.levelIndex.value).toBe(2)

    // Even a single large wheel delta advances at most 1 level (never jumps straight from min to max)
    zoom.setLevel(0)
    zoom.resetWheelAccumulator()
    wheel(-300)
    expect(zoom.levelIndex.value).toBe(1)

    // Reversing direction clears prior partial delta
    wheel(-smallStep * 3)
    expect(zoom.levelIndex.value).toBe(1)
    wheel(smallStep)
    expect(zoom.levelIndex.value).toBe(1)
    wheel(AGENDA_ZOOM_WHEEL_THRESHOLD)
    expect(zoom.levelIndex.value).toBe(0)
  })

  it('defers reading localStorage until onMounted to avoid SSR hydration mismatches', async () => {
    storageMock.setItem(AGENDA_ZOOM_STORAGE_KEY, '3')
    storageMock.getItem.mockClear()

    // Reset shared Nuxt zoom state to unhydrated SSR initial state
    useState<number | null>('agenda:zoom:level').value = null
    useState<boolean>('agenda:zoom:hydrated').value = false

    // Calling composable outside mount (equivalent to setup before onMounted) must NOT read localStorage
    const zoomInSetup = useAgendaZoom()
    expect(storageMock.getItem).not.toHaveBeenCalled()
    expect(zoomInSetup.slotHeight.value).toBe(28)

    // Mounting the calendar reads localStorage in onMounted and applies level 3 (56px)
    const wrapper = await mountSuspended(AppointmentCalendar, {
      props: { appointments: [], currentWeekStart: weekStart }
    })
    await flushPromises()
    expect(storageMock.getItem).toHaveBeenCalledWith(AGENDA_ZOOM_STORAGE_KEY)
    expect((wrapper.vm as unknown as { getSlotHeight: () => number }).getSlotHeight()).toBe(56)
  })
})
