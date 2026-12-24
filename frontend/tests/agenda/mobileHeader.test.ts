import { describe, expect, it, vi, beforeEach } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { ref } from 'vue'
import type { Appointment, Cabinet, Professional } from '../../app/types'
import { formatMobileHeaderDate, uppercaseFirst } from '../../module_layers/agenda/frontend/utils/date'
import AppointmentMobileDayView from '../../module_layers/agenda/frontend/components/clinical/AppointmentMobileDayView.vue'

interface ProfessionalWithColor extends Professional {
  color: string
}

const sampleProfessionals: ProfessionalWithColor[] = [
  {
    id: 'prof-1',
    first_name: 'Elena',
    last_name: 'Martín',
    email: 'elena@demo.clinic',
    role: 'dentist',
    is_active: true,
    color: '#0EA5E9'
  }
]

const sampleCabinets: Cabinet[] = [
  { id: 'cab-1', name: 'Gabinete 1', color: '#10B981', display_order: 1, is_active: true }
]

function makeApt(id: string, dayIso: string, status: Appointment['status'] = 'scheduled'): Appointment {
  return {
    id,
    clinic_id: 'clinic-1',
    patient_id: 'pat-1',
    professional_id: 'prof-1',
    cabinet: 'Gabinete 1',
    start_time: `${dayIso}T10:00:00+01:00`,
    end_time: `${dayIso}T10:30:00+01:00`,
    status,
    reason: 'Revisión',
    notes: '',
    patient: { id: 'pat-1', first_name: 'Sofía', last_name: 'Delgado' }
  } as Appointment
}

// useProfessionals is a host Nuxt auto-import, so vi.stubGlobal does not reach
// it: the real composable would fire a request that can settle after the test
// environment is torn down (flaky "unhandled error" in CI).
const { pageComposables } = vi.hoisted(() => ({
  pageComposables: { useProfessionals: undefined as undefined | (() => unknown) }
}))
mockNuxtImport('useProfessionals', original => (...args: unknown[]) =>
  pageComposables.useProfessionals ? pageComposables.useProfessionals() : (original as (...a: unknown[]) => unknown)(...args))

describe('mobile agenda date formatting helpers (#1693)', () => {
  it('uppercaseFirst uppercases only the first character and leaves the rest untouched', () => {
    expect(uppercaseFirst('vie, 18 dic.', 'es-ES')).toBe('Vie, 18 dic.')
    expect(uppercaseFirst('fri, dec 18', 'en-US')).toBe('Fri, dec 18')
    expect(uppercaseFirst('área dental', 'es-ES')).toBe('Área dental')
    expect(uppercaseFirst('', 'es-ES')).toBe('')
  })

  it('formatMobileHeaderDate formats short single-line sentence-case dates in es and en', () => {
    const friday = new Date(2026, 11, 18, 12, 0, 0)
    const es = formatMobileHeaderDate(friday, 'es-ES')
    const en = formatMobileHeaderDate(friday, 'en-US')

    expect(es).toMatch(/^Vie/)
    expect(es).toContain('18')
    expect(es).toMatch(/dic/i)
    // Month abbreviation in Spanish must remain lowercase (sentence case, not Title Case)
    expect(es).not.toMatch(/Dic/)
    expect(es).not.toContain('2026')

    expect(en).toMatch(/^Fri/)
    expect(en).toContain('18')
    expect(en).toContain('Dec')
    expect(en).not.toContain('2026')
  })
})

describe('AppointmentMobileDayView header layout (#1693)', () => {
  beforeEach(() => {
    vi.stubGlobal('useScheduleAvailability', () => ({
      fetch: vi.fn(async () => null)
    }))
    vi.stubGlobal('useWeekAvailability', () => ({
      load: vi.fn(async () => ({ byId: {}, chips: {} }))
    }))
    vi.stubGlobal('useClinic', () => ({
      currentClinic: ref({ id: 'clinic-1', name: 'Clínica Demo', timezone: 'Europe/Madrid', cabinets: sampleCabinets }),
      cabinets: ref(sampleCabinets)
    }))
    vi.stubGlobal('useAuth', () => ({
      user: ref({ id: 'prof-1', first_name: 'Elena', last_name: 'Martín', role: 'admin' })
    }))
  })

  it('renders header sections vertically stacked with full-width 7-column week strip and no capitalize class', async () => {
    const currentDate = new Date(2026, 11, 18, 10, 0, 0) // Fri 2026-12-18
    const wrapper = await mountSuspended(AppointmentMobileDayView, {
      props: {
        appointments: [makeApt('a1', '2026-12-18')],
        professionals: sampleProfessionals,
        cabinets: sampleCabinets,
        currentDate
      }
    })
    await flushPromises()

    const header = wrapper.find('[data-testid="mobile-agenda-header"]')
    expect(header.exists()).toBe(true)
    expect(header.classes()).toContain('flex')
    expect(header.classes()).toContain('flex-col')

    const children = header.element.children
    expect(children.length).toBeGreaterThanOrEqual(3)
    expect(children[0]?.getAttribute('data-testid')).toBe('mobile-date-nav')
    expect(children[1]?.getAttribute('data-testid')).toBe('mobile-week-strip')

    const weekStrip = wrapper.find('[data-testid="mobile-week-strip"]')
    expect(weekStrip.classes()).toContain('grid')
    expect(weekStrip.classes()).toContain('grid-cols-7')
    expect(weekStrip.classes()).toContain('w-full')

    const dateLabel = wrapper.find('[data-testid="mobile-header-date"]')
    expect(dateLabel.exists()).toBe(true)
    expect(dateLabel.classes()).not.toContain('capitalize')
    expect(dateLabel.classes()).toContain('whitespace-nowrap')
  })

  it('shows a dot only on days with non-cancelled appointments and keeps the count in aria-label', async () => {
    const currentDate = new Date(2026, 11, 16, 10, 0, 0) // Wed 2026-12-16
    const wrapper = await mountSuspended(AppointmentMobileDayView, {
      props: {
        appointments: [
          makeApt('a1', '2026-12-16', 'scheduled'),
          makeApt('a2', '2026-12-16', 'confirmed'),
          makeApt('a3', '2026-12-17', 'cancelled')
        ],
        professionals: sampleProfessionals,
        cabinets: sampleCabinets,
        currentDate
      }
    })
    await flushPromises()

    const days = wrapper.findAll('[data-testid="mobile-week-day"]')
    expect(days).toHaveLength(7)

    const wed = days.find(d => d.attributes('data-date') === '2026-12-16')!
    const thu = days.find(d => d.attributes('data-date') === '2026-12-17')!
    const mon = days.find(d => d.attributes('data-date') === '2026-12-14')!

    // Wednesday has 2 active appointments -> dot present, count in aria-label, no visible count bubble
    expect(wed.find('[data-testid="mobile-day-dot"]').exists()).toBe(true)
    expect(wed.attributes('aria-label')).toContain('2')
    expect(wed.text()).not.toContain('2\n')
    expect(wed.find('[data-testid="mobile-day-number"]').classes()).toContain('rounded-full')
    expect(wed.attributes('aria-pressed')).toBe('true')

    // Thursday has only a cancelled appointment -> no dot
    expect(thu.find('[data-testid="mobile-day-dot"]').exists()).toBe(false)
    // Monday has no appointments -> no dot
    expect(mon.find('[data-testid="mobile-day-dot"]').exists()).toBe(false)
  })

  it('renders a visible Today button that emits date-change with today', async () => {
    const pastDate = new Date(2026, 0, 5, 10, 0, 0)
    const wrapper = await mountSuspended(AppointmentMobileDayView, {
      props: {
        appointments: [],
        professionals: sampleProfessionals,
        cabinets: sampleCabinets,
        currentDate: pastDate
      }
    })
    await flushPromises()

    const todayBtn = wrapper.find('[data-testid="mobile-today-btn"]')
    expect(todayBtn.exists()).toBe(true)
    expect(todayBtn.text().trim()).toMatch(/^(Hoy|Today)$/i)

    await todayBtn.trigger('click')
    const emitted = wrapper.emitted('date-change')
    expect(emitted).toBeTruthy()
    const jumped = emitted![0]![0] as Date
    const now = new Date()
    expect(jumped.getFullYear()).toBe(now.getFullYear())
    expect(jumped.getMonth()).toBe(now.getMonth())
    expect(jumped.getDate()).toBe(now.getDate())
  })

  it('hides the page title header on mobile while keeping it on desktop (md:block)', async () => {
    const { default: AppointmentsPage } = await import('../../module_layers/agenda/frontend/pages/appointments/index.vue')
    vi.stubGlobal('useAppointments', () => ({
      appointments: ref([]),
      isLoading: ref(false),
      error: ref(null),
      fetchAppointments: vi.fn(async () => []),
      updateAppointment: vi.fn(async () => ({}))
    }))
    pageComposables.useProfessionals = () => ({
      professionals: ref(sampleProfessionals),
      fetchProfessionals: vi.fn(async () => {}),
      getProfessionalColor: () => '#0EA5E9'
    })

    const wrapper = await mountSuspended(AppointmentsPage, {
      global: {
        stubs: {
          AppointmentModal: true,
          CompletionFollowupHost: true
        }
      }
    })
    await flushPromises()

    const pageHeader = wrapper.find('header')
    expect(pageHeader.exists()).toBe(true)
    expect(pageHeader.classes()).toContain('hidden')
    expect(pageHeader.classes()).toContain('md:block')
    wrapper.unmount()
  })
})
