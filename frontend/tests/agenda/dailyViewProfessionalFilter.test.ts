import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import type { Appointment } from '~~/app/types'
import AppointmentDailyView from '../../module_layers/agenda/frontend/components/clinical/AppointmentDailyView.vue'

const { get, computeBlocked } = vi.hoisted(() => ({
  get: vi.fn(async () => ({ data: [] })),
  computeBlocked: vi.fn(async () => [])
}))

const allProfessionals = [
  { id: 'p1', first_name: 'Ana', last_name: 'Uno', color: '#2563EB' },
  { id: 'p2', first_name: 'Beto', last_name: 'Dos', color: '#10B981' },
  { id: 'p3', first_name: 'Clara', last_name: 'Tres', color: '#F59E0B' }
]

mockNuxtImport('useApi', () => () => ({
  get,
  post: vi.fn(async () => ({ data: [] })),
  patch: vi.fn(),
  put: vi.fn(),
  del: vi.fn(),
  raw: vi.fn()
}))

mockNuxtImport('useProfessionals', () => () => ({
  professionals: ref(allProfessionals),
  fetchProfessionals: vi.fn(async () => {}),
  getProfessionalColor: (id: string) => allProfessionals.find(p => p.id === id)?.color ?? '#000000'
}))

const dayDate = new Date('2026-12-09T00:00:00')

function makeApt(id: string, professionalId: string): Appointment {
  return {
    id,
    clinic_id: 'c1',
    patient_id: 'pat-1',
    professional_id: professionalId,
    cabinet: 'Gabinete 1',
    cabinet_id: 'cab-1',
    cabinet_assigned_at: null,
    cabinet_assigned_by: null,
    start_time: '2026-12-09T10:00:00+01:00',
    end_time: '2026-12-09T10:30:00+01:00',
    treatment_type: 'Revision',
    status: 'scheduled',
    current_status_since: '2026-12-09T08:00:00Z',
    created_at: '2026-12-09T08:00:00Z',
    updated_at: '2026-12-09T08:00:00Z',
    treatments: [],
    patient: { id: 'pat-1', first_name: 'Luis', last_name: 'Test' }
  } as unknown as Appointment
}

beforeEach(() => {
  computeBlocked.mockClear()
  vi.stubGlobal('useAppointmentNotesIndicator', () => ({ has: () => false }))
  vi.stubGlobal('useCalendarBounds', () => ({ compute: async () => ({ startHour: 8, endHour: 21 }) }))
  vi.stubGlobal('useBlockedSegments', () => ({ compute: computeBlocked }))
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(680)
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('day view professional filter (#1686)', () => {
  it('hides deselected professional columns, filters availability fetch, and drags across visible columns only', async () => {
    const visible = [allProfessionals[0]!, allProfessionals[2]!] // p2 deselected
    const apt = makeApt('a1', 'p1')

    const wrapper = await mountSuspended(AppointmentDailyView, {
      props: {
        appointments: [apt],
        professionals: allProfessionals,
        visibleProfessionals: visible,
        currentDate: dayDate
      }
    })
    await flushPromises()

    const headers = wrapper.findAll('[data-testid="daily-professional-header"]')
    expect(headers).toHaveLength(2)
    expect(headers[0]!.text()).toContain('Ana Uno')
    expect(headers[1]!.text()).toContain('Clara Tres')
    expect(wrapper.text()).not.toContain('Beto Dos')

    // Availability / blocked segments requested only for visible professionals
    expect(computeBlocked).toHaveBeenCalledWith(expect.objectContaining({
      professionals: visible
    }))

    // Dragging horizontally across 1 column (totalWidth = 680 - 68 = 612 -> 306px per column)
    // must move the appointment from p1 to p3 (the next visible column), NOT hidden p2.
    type DragVm = {
      startDrag: (a: unknown, e: unknown, t: 'move' | 'resize') => void
    }
    const vm = wrapper.vm as unknown as DragVm
    vm.startDrag(apt, { clientX: 100, clientY: 100, preventDefault() {}, stopPropagation() {} }, 'move')
    document.dispatchEvent(new MouseEvent('mousemove', { clientX: 400, clientY: 100 }))
    document.dispatchEvent(new MouseEvent('mouseup'))
    await flushPromises()

    expect(wrapper.emitted('appointment-move')?.[0]).toEqual(['a1', 'p3', '10:00', '10:30'])
  })

  it('sizes overlap columns using visible professionals so hiding 1 of 3 avoids unnecessary "+K" overflow', async () => {
    // Container width 468px minus 68px gutter = 400px usable:
    // - 3 columns -> 133.3px/col (< 3 * 64px = 192px) -> triggers "+K" pill
    // - 2 visible columns -> 200px/col (>= 192px) -> all 3 overlapping cards fit with no "+K"
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(468)
    vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(468)

    const overlapping = [
      makeApt('o1', 'p1'),
      makeApt('o2', 'p1'),
      makeApt('o3', 'p1')
    ]

    const wrapper = await mountSuspended(AppointmentDailyView, {
      props: {
        appointments: overlapping,
        professionals: allProfessionals,
        visibleProfessionals: allProfessionals,
        currentDate: dayDate
      }
    })
    await flushPromises()

    expect(wrapper.findAll('[data-testid="overlap-overflow-pill"]')).toHaveLength(1)
    expect(wrapper.findAll('[data-testid="agenda-appointment-card"]').length).toBeLessThan(3)

    // Hide p2 -> 2 visible columns -> column width expands to 200px, all 3 cards fit without "+K"
    await wrapper.setProps({
      visibleProfessionals: [allProfessionals[0]!, allProfessionals[2]!]
    })
    await flushPromises()

    expect(wrapper.findAll('[data-testid="overlap-overflow-pill"]')).toHaveLength(0)
    expect(wrapper.findAll('[data-testid="agenda-appointment-card"]')).toHaveLength(3)
  })

  it('shows all professionals when visibleProfessionals is empty (same rule as week view)', async () => {
    const wrapper = await mountSuspended(AppointmentDailyView, {
      props: {
        appointments: [],
        professionals: allProfessionals,
        visibleProfessionals: [],
        currentDate: dayDate
      }
    })
    await flushPromises()

    const headers = wrapper.findAll('[data-testid="daily-professional-header"]')
    expect(headers).toHaveLength(3)
  })

  it('updates day-view columns when toggling professional chips and restores all on "Select all"', async () => {
    const { default: AppointmentsPage } = await import('../../module_layers/agenda/frontend/pages/appointments/index.vue')

    vi.stubGlobal('useAppointments', () => ({
      appointments: ref([]),
      isLoading: ref(false),
      error: ref(null),
      fetchAppointments: vi.fn(async () => {}),
      updateAppointment: vi.fn(async () => {})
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

    // Switch to day view via segmented control button (exact match so "Today" is not picked)
    const buttons = wrapper.findAll('button')
    const dayBtn = buttons.find(b => /^(day|día)$/i.test(b.text().trim()))
    expect(dayBtn).toBeDefined()
    await dayBtn!.trigger('click')
    await flushPromises()
    await new Promise(resolve => setTimeout(resolve, 20))
    await flushPromises()

    expect(wrapper.findAll('[data-testid="daily-professional-header"]')).toHaveLength(3)

    // Deselect "Beto Dos" via its filter chip -> 2 columns remain
    const betoChip = wrapper.findAll('button').find(b => b.text().includes('Beto Dos'))
    expect(betoChip).toBeDefined()
    await betoChip!.trigger('click')
    await flushPromises()

    const afterDeselect = wrapper.findAll('[data-testid="daily-professional-header"]')
    expect(afterDeselect).toHaveLength(2)
    expect(afterDeselect.map(h => h.text()).join(' ')).not.toContain('Beto Dos')

    // Deselect remaining two -> empty selection shows all 3 columns (same rule as week view)
    await wrapper.findAll('button').find(b => b.text().includes('Ana Uno'))!.trigger('click')
    await wrapper.findAll('button').find(b => b.text().includes('Clara Tres'))!.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[data-testid="daily-professional-header"]')).toHaveLength(3)

    // Click "All" / "Todos" -> restores all 3 selected chips and all 3 columns
    const selectAllBtn = wrapper.findAll('button').find(b => /^(all|todos|select all|seleccionar tod.*)$/i.test(b.text().trim()))
    expect(selectAllBtn).toBeDefined()
    await selectAllBtn!.trigger('click')
    await flushPromises()

    expect(wrapper.findAll('[data-testid="daily-professional-header"]')).toHaveLength(3)
  })
})
