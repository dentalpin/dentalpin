import { afterEach, describe, expect, it, vi, beforeEach } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import type { Appointment, Cabinet, Professional } from '../../app/types'
import { PERMISSIONS } from '../../app/config/permissions'
import {
  findNextFreeSlotInRange,
  type FreeSlotEntry,
  type TimelineEntry
} from '../../module_layers/agenda/frontend/composables/useFreeSlots'
import type { AvailabilityPayload } from '../../module_layers/agenda/frontend/composables/useScheduleAvailability'
import { clearSlots, registerSlot } from '../../app/composables/useModuleSlots'
import {
  buildTelHref,
  evaluateSwipeGesture,
  formatCompactProfessionalLabel
} from '../../module_layers/agenda/frontend/utils/mobileAgenda'
import AppointmentMobileTimeline from '../../module_layers/agenda/frontend/components/clinical/AppointmentMobileTimeline.vue'
import AppointmentMobileQuickActionsSheet from '../../module_layers/agenda/frontend/components/clinical/AppointmentMobileQuickActionsSheet.vue'
import AppointmentMobileDaySummary from '../../module_layers/agenda/frontend/components/clinical/AppointmentMobileDaySummary.vue'

const mockCan = vi.hoisted(() => vi.fn<(perm: string) => boolean>(() => true))
mockNuxtImport('usePermissions', () => () => ({ can: mockCan }))

interface ProfessionalWithColor extends Professional {
  color: string
}

const professionals: ProfessionalWithColor[] = [
  {
    id: 'prof-1',
    first_name: 'Elena',
    last_name: 'Martín',
    email: 'elena@demo.clinic',
    role: 'dentist',
    is_active: true,
    color: '#0EA5E9'
  },
  {
    id: 'prof-2',
    first_name: 'Lucas',
    last_name: 'Navarro',
    email: 'lucas@demo.clinic',
    role: 'hygienist',
    is_active: true,
    color: '#10B981'
  }
]

const cabinets: Cabinet[] = [
  { id: 'cab-1', name: 'Gabinete 1', color: '#0EA5E9', display_order: 1, is_active: true },
  { id: 'cab-2', name: 'Gabinete 2', color: '#10B981', display_order: 2, is_active: true }
]

function makeApt(overrides: Partial<Appointment> & { id: string, start_time: string, end_time: string }): Appointment {
  return {
    clinic_id: 'clinic-1',
    patient_id: 'pat-1',
    professional_id: 'prof-1',
    cabinet: 'Gabinete 1',
    cabinet_id: 'cab-1',
    cabinet_assigned_at: null,
    cabinet_assigned_by: null,
    status: 'scheduled',
    current_status_since: overrides.start_time,
    created_at: overrides.start_time,
    updated_at: overrides.start_time,
    treatment_type: 'Revisión dental',
    patient: {
      id: 'pat-1',
      clinic_id: 'clinic-1',
      first_name: 'Sofía',
      last_name: 'Delgado',
      phone: '+34 600 111 222',
      status: 'active',
      do_not_contact: false,
      has_complete_billing_info: false,
      created_at: overrides.start_time,
      updated_at: overrides.start_time
    },
    ...overrides
  }
}

describe('slot search across days (#1692)', () => {
  const resource = { kind: 'professional' as const, id: 'prof-1' }

  it('finds the next free gap across days and respects duration', () => {
    const startDate = new Date(2026, 11, 17, 0, 0, 0)
    const now = new Date(2026, 11, 17, 10, 0, 0)
    const availability: AvailabilityPayload = {
      timezone: 'Europe/Madrid',
      ranges: [
        // Day 1 (Dec 17): open 09:00–12:00, closed rest of day
        { start: '2026-12-17T09:00:00+01:00', end: '2026-12-17T12:00:00+01:00', state: 'open', professional_id: 'prof-1', reason: null },
        { start: '2026-12-17T12:00:00+01:00', end: '2026-12-17T21:00:00+01:00', state: 'clinic_closed', professional_id: null, reason: null },
        // Day 2 (Dec 18): open 09:00–12:00
        { start: '2026-12-18T09:00:00+01:00', end: '2026-12-18T12:00:00+01:00', state: 'open', professional_id: 'prof-1', reason: null },
        { start: '2026-12-18T12:00:00+01:00', end: '2026-12-18T21:00:00+01:00', state: 'clinic_closed', professional_id: null, reason: null }
      ]
    }
    const appointments = [
      // Dec 17: leaves only a 15-min gap (10:00–10:15) after now, then booked 10:15–12:00
      makeApt({ id: 'a1', start_time: '2026-12-17T09:00:00+01:00', end_time: '2026-12-17T10:00:00+01:00' }),
      makeApt({ id: 'a2', start_time: '2026-12-17T10:15:00+01:00', end_time: '2026-12-17T12:00:00+01:00' }),
      // Dec 18: booked 09:00–10:00, free 10:00–12:00
      makeApt({ id: 'a3', start_time: '2026-12-18T09:00:00+01:00', end_time: '2026-12-18T10:00:00+01:00' })
    ]

    // 15-min search picks today's 10:00–10:15 gap
    const match15 = findNextFreeSlotInRange({
      appointments,
      availability,
      resource,
      startDate,
      days: 3,
      minDurationMin: 15,
      now
    })
    expect(match15).not.toBeNull()
    expect(match15!.date.getDate()).toBe(17)
    expect(match15!.slot.start.getHours()).toBe(10)
    expect(match15!.slot.start.getMinutes()).toBe(0)
    expect(match15!.slot.durationMin).toBe(15)

    // 45-min search skips today's 15-min gap and finds Dec 18 10:00–12:00
    const match45 = findNextFreeSlotInRange({
      appointments,
      availability,
      resource,
      startDate,
      days: 3,
      minDurationMin: 45,
      now
    })
    expect(match45).not.toBeNull()
    expect(match45!.date.getDate()).toBe(18)
    expect(match45!.slot.start.getHours()).toBe(10)
    expect(match45!.slot.durationMin).toBe(120)
  })

  it('returns null when no qualifying gap exists in the entire window', () => {
    const startDate = new Date(2026, 11, 17, 0, 0, 0)
    const now = new Date(2026, 11, 17, 9, 0, 0)
    const availability: AvailabilityPayload = {
      timezone: 'Europe/Madrid',
      ranges: [
        { start: '2026-12-17T08:00:00+01:00', end: '2026-12-17T21:00:00+01:00', state: 'clinic_closed', professional_id: null, reason: null },
        { start: '2026-12-18T08:00:00+01:00', end: '2026-12-18T21:00:00+01:00', state: 'clinic_closed', professional_id: null, reason: null }
      ]
    }
    const none = findNextFreeSlotInRange({
      appointments: [],
      availability,
      resource,
      startDate,
      days: 2,
      minDurationMin: 30,
      now
    })
    expect(none).toBeNull()
  })
})

describe('mobile utility helpers (#1692)', () => {
  it('enforces swipe threshold (~60px) and ignores mostly-vertical gestures', () => {
    expect(evaluateSwipeGesture(-59, 0)).toBeNull()
    expect(evaluateSwipeGesture(59, 0)).toBeNull()
    expect(evaluateSwipeGesture(-60, 10)).toBe('next')
    expect(evaluateSwipeGesture(75, -15)).toBe('prev')
    // Mostly vertical scroll should be ignored even if |dx| >= 60
    expect(evaluateSwipeGesture(-70, 90)).toBeNull()
    expect(evaluateSwipeGesture(65, 50)).toBeNull()
  })

  it('builds sanitized tel: links', () => {
    expect(buildTelHref('+34 600-111-222')).toBe('tel:+34600111222')
    expect(buildTelHref('')).toBeNull()
  })

  it('formats compact professional labels', () => {
    expect(formatCompactProfessionalLabel({ first_name: 'Elena', last_name: 'Martín' })).toBe('Elena M.')
    expect(formatCompactProfessionalLabel({ first_name: 'Marian', last_name: '' })).toBe('Marian')
  })
})

describe('AppointmentMobileTimeline card variants, gap sizing & now line (#1692)', () => {
  beforeEach(() => {
    vi.stubGlobal('useAppointmentNotesIndicator', () => ({
      has: () => false,
      fetchFor: vi.fn()
    }))
  })

  const day = new Date(2026, 11, 17, 0, 0, 0)
  const scheduledApt = makeApt({
    id: 'apt-scheduled',
    start_time: '2026-12-17T09:00:00+01:00',
    end_time: '2026-12-17T09:45:00+01:00',
    status: 'scheduled',
    treatment_type: 'Empaste molar'
  })
  const confirmedApt = makeApt({
    id: 'apt-confirmed',
    start_time: '2026-12-17T10:00:00+01:00',
    end_time: '2026-12-17T10:30:00+01:00',
    status: 'confirmed',
    treatment_type: 'Limpieza'
  })
  const shortGap: FreeSlotEntry = {
    type: 'free',
    start: new Date(2026, 11, 17, 9, 45, 0),
    end: new Date(2026, 11, 17, 10, 0, 0),
    durationMin: 15,
    qualifies: true
  }
  const bigGap: FreeSlotEntry = {
    type: 'free',
    start: new Date(2026, 11, 17, 10, 30, 0),
    end: new Date(2026, 11, 17, 11, 30, 0),
    durationMin: 60,
    qualifies: true
  }

  const entries: TimelineEntry[] = [
    { type: 'busy', start: new Date(2026, 11, 17, 9, 0, 0), end: new Date(2026, 11, 17, 9, 45, 0), appointment: scheduledApt },
    shortGap,
    { type: 'busy', start: new Date(2026, 11, 17, 10, 0, 0), end: new Date(2026, 11, 17, 10, 30, 0), appointment: confirmedApt },
    bigGap
  ]

  it('hides professional row when filtered to 1 professional, hides scheduled status, hides cabinet when <=1 cabinet, and splits short vs big gaps', async () => {
    const wrapper = await mountSuspended(AppointmentMobileTimeline, {
      props: {
        entries,
        professionals,
        currentDate: day,
        filteredBySingleProfessional: true,
        cabinetCount: 1,
        nowOverride: new Date(2026, 11, 17, 9, 50, 0)
      }
    })
    await flushPromises()

    const cards = wrapper.findAll('[data-testid="mobile-appointment-card"]')
    expect(cards).toHaveLength(2)

    // Card 1: scheduled -> status hidden, professional hidden, cabinet hidden, treatment & duration shown
    expect(cards[0]!.find('[data-testid="mobile-card-status"]').exists()).toBe(false)
    expect(cards[0]!.find('[data-testid="mobile-card-professional"]').exists()).toBe(false)
    expect(cards[0]!.find('[data-testid="mobile-card-cabinet"]').exists()).toBe(false)
    expect(cards[0]!.find('[data-testid="mobile-card-treatment"]').text()).toBe('Empaste molar')
    expect(cards[0]!.find('[data-testid="mobile-card-duration"]').text()).toBe('45m')

    // Card 2: confirmed -> exceptional status shown
    expect(cards[1]!.find('[data-testid="mobile-card-status"]').exists()).toBe(true)

    // Short gap (< 30 min) renders compact row; big gap (>= 30 min) renders prominent block
    expect(wrapper.findAll('[data-testid="mobile-free-slot-compact"]')).toHaveLength(1)
    expect(wrapper.findAll('[data-testid="mobile-free-slot-block"]')).toHaveLength(1)
  })

  it('shows professional row when NOT filtered to 1 professional and shows cabinet when clinic has >1 cabinet', async () => {
    const wrapper = await mountSuspended(AppointmentMobileTimeline, {
      props: {
        entries,
        professionals,
        currentDate: day,
        filteredBySingleProfessional: false,
        cabinetCount: 2,
        nowOverride: new Date(2026, 11, 17, 9, 50, 0)
      }
    })
    await flushPromises()

    const cards = wrapper.findAll('[data-testid="mobile-appointment-card"]')
    expect(cards[0]!.find('[data-testid="mobile-card-professional"]').exists()).toBe(true)
    expect(cards[0]!.find('[data-testid="mobile-card-cabinet"]').exists()).toBe(true)
  })

  it('renders the now line only when viewing today and hides it on other days', async () => {
    const todayWrapper = await mountSuspended(AppointmentMobileTimeline, {
      props: {
        entries,
        professionals,
        currentDate: new Date(2026, 11, 17, 0, 0, 0),
        nowOverride: new Date(2026, 11, 17, 9, 50, 0)
      }
    })
    await flushPromises()
    expect(todayWrapper.find('[data-testid="mobile-now-line"]').exists()).toBe(true)

    const tomorrowWrapper = await mountSuspended(AppointmentMobileTimeline, {
      props: {
        entries,
        professionals,
        currentDate: new Date(2026, 11, 18, 0, 0, 0),
        nowOverride: new Date(2026, 11, 17, 9, 50, 0)
      }
    })
    await flushPromises()
    expect(tomorrowWrapper.find('[data-testid="mobile-now-line"]').exists()).toBe(false)
  })
})

describe('AppointmentMobileQuickActionsSheet visibility by permission and phone (#1692)', () => {
  const transitionMock = vi.fn(async () => ({}))

  beforeEach(() => {
    transitionMock.mockClear()
    vi.stubGlobal('useAppointments', () => ({
      transition: transitionMock
    }))
    vi.stubGlobal('useCompletionFollowup', () => ({
      trigger: vi.fn()
    }))
  })

  afterEach(() => {
    clearSlots('appointment.mobile.quick_actions')
  })

  it('shows phone, status change, move, open and cancel when user has write permission and phone', async () => {
    mockCan.mockImplementation((perm: string) => perm === PERMISSIONS.appointments.write)

    const apt = makeApt({
      id: 'apt-1',
      start_time: '2026-12-17T09:00:00+01:00',
      end_time: '2026-12-17T09:30:00+01:00',
      status: 'scheduled'
    })

    const wrapper = await mountSuspended(AppointmentMobileQuickActionsSheet, {
      props: { open: true, appointment: apt },
      global: {
        stubs: {
          USlideover: { template: '<div><slot name="body" /></div>' }
        }
      }
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="qa-call"]').attributes('href')).toBe('tel:+34600111222')
    // No raw wa.me link: agenda cannot check WhatsApp consent itself.
    expect(wrapper.find('a[href^="https://wa.me"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="qa-status-checked_in"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="qa-move"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="qa-open"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="qa-cancel"]').exists()).toBe(true)

    // Cancel requires confirmation step before invoking transition API
    await wrapper.find('[data-testid="qa-cancel"]').trigger('click')
    expect(transitionMock).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="qa-cancel-confirm"]').exists()).toBe(true)
    await wrapper.find('[data-testid="qa-cancel-confirm-btn"]').trigger('click')
    await flushPromises()
    expect(transitionMock).toHaveBeenCalledWith('apt-1', 'cancelled', undefined)
  })

  it('hides write actions without permission and hides phone actions when patient has no phone', async () => {
    mockCan.mockImplementation(() => false)

    const apt = makeApt({
      id: 'apt-2',
      start_time: '2026-12-17T09:00:00+01:00',
      end_time: '2026-12-17T09:30:00+01:00',
      status: 'scheduled',
      patient: {
        id: 'pat-2',
        clinic_id: 'clinic-1',
        first_name: 'Carla',
        last_name: 'Rubio',
        phone: undefined,
        status: 'active',
        do_not_contact: false,
        has_complete_billing_info: false,
        created_at: '2026-12-17T09:00:00+01:00',
        updated_at: '2026-12-17T09:00:00+01:00'
      }
    })

    const wrapper = await mountSuspended(AppointmentMobileQuickActionsSheet, {
      props: { open: true, appointment: apt },
      global: {
        stubs: {
          USlideover: { template: '<div><slot name="body" /></div>' }
        }
      }
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="qa-call"]').exists()).toBe(false)
    expect(wrapper.find('a[href^="https://wa.me"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="qa-status-checked_in"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="qa-move"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="qa-cancel"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="qa-open"]').exists()).toBe(true)
  })

  it('renders contact actions from the appointment.mobile.quick_actions slot with the patient', async () => {
    mockCan.mockImplementation(() => true)
    registerSlot('appointment.mobile.quick_actions', {
      id: 'test.appointment.mobile.quick_actions',
      component: defineComponent({
        props: { ctx: { type: Object, required: true } },
        setup(props) {
          const ctx = props.ctx as { appointment: { id: string }, patient: { id: string } }
          return () => h('button', { 'data-testid': 'qa-slot-entry' }, `${ctx.appointment.id}:${ctx.patient.id}`)
        }
      })
    })

    const apt = makeApt({
      id: 'apt-3',
      start_time: '2026-12-17T09:00:00+01:00',
      end_time: '2026-12-17T09:30:00+01:00'
    })
    const wrapper = await mountSuspended(AppointmentMobileQuickActionsSheet, {
      props: { open: true, appointment: apt },
      global: {
        stubs: {
          USlideover: { template: '<div><slot name="body" /></div>' }
        }
      }
    })
    await flushPromises()

    const entry = wrapper.find('[data-testid="qa-contact-actions"] [data-testid="qa-slot-entry"]')
    expect(entry.exists()).toBe(true)
    expect(entry.text()).toBe('apt-3:pat-1')
  })
})

describe('AppointmentMobileDaySummary compact resource picker (#1692)', () => {
  it('shows compact picker button and emits select-resource when picking from bottom sheet', async () => {
    const wrapper = await mountSuspended(AppointmentMobileDaySummary, {
      props: {
        resourceKind: 'professional',
        resourceId: 'prof-1',
        professionals,
        cabinets,
        summary: { totalFreeMin: 120, nextFreeStart: null, nextFreeDurationMin: null, qualifyingGapsCount: 2 },
        minDurationMin: 20
      },
      global: {
        stubs: {
          USlideover: { props: ['open'], template: '<div v-if="open"><slot name="body" /></div>' }
        }
      }
    })
    await flushPromises()

    const pickerBtn = wrapper.find('[data-testid="mobile-resource-picker-btn"]')
    expect(pickerBtn.exists()).toBe(true)
    expect(pickerBtn.text()).toContain('Elena M.')
    expect(wrapper.find('[data-testid="mobile-find-slot-btn"]').exists()).toBe(true)

    await pickerBtn.trigger('click')
    expect(wrapper.find('[data-testid="mobile-resource-sheet"]').exists()).toBe(true)

    await wrapper.find('[data-testid="resource-option-cab-Gabinete 2"]').trigger('click')
    expect(wrapper.emitted('select-resource')?.[0]).toEqual([{ kind: 'cabinet', id: 'Gabinete 2' }])
  })
})
