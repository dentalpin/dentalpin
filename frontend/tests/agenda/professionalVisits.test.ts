import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AppointmentCalendar from '../../module_layers/agenda/frontend/components/clinical/AppointmentCalendar.vue'
import AppointmentDailyView from '../../module_layers/agenda/frontend/components/clinical/AppointmentDailyView.vue'
import AppointmentMobileDaySummary from '../../module_layers/agenda/frontend/components/clinical/AppointmentMobileDaySummary.vue'
import ProfessionalVisitDaysModal from '../../module_layers/agenda/frontend/components/clinical/ProfessionalVisitDaysModal.vue'
import {
  formatVisitTimeRange,
  getContrastTextColor,
  groupVisitsByDate,
  useProfessionalVisits,
  type ProfessionalVisit
} from '../../module_layers/agenda/frontend/composables/useProfessionalVisits'

const { apiGet, apiPut, apiDelete, apiRaw, toastAdd } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiPut: vi.fn(),
  apiDelete: vi.fn(),
  apiRaw: vi.fn(),
  toastAdd: vi.fn()
}))

mockNuxtImport('useApi', () => () => ({
  get: apiGet,
  put: apiPut,
  del: apiDelete,
  raw: apiRaw
}))

mockNuxtImport('useToast', () => () => ({
  add: toastAdd
}))

const professionals = [
  {
    id: 'prof-1',
    first_name: 'Clara',
    last_name: 'Vega',
    role: 'dentist' as const,
    color: '#1d4ed8'
  },
  {
    id: 'prof-2',
    first_name: 'Mateo',
    last_name: 'Ríos',
    role: 'dentist' as const,
    color: '#facc15'
  }
]

function makeVisit(overrides: Partial<ProfessionalVisit> = {}): ProfessionalVisit {
  return {
    id: 'visit-1',
    clinic_id: 'clinic-1',
    user_id: 'prof-1',
    visit_date: '2026-05-04',
    start_time: '09:30:00',
    end_time: '14:00:00',
    note: 'Ortodoncia',
    created_at: '2026-05-01T08:00:00Z',
    updated_at: '2026-05-01T08:00:00Z',
    ...overrides
  }
}

beforeEach(() => {
  apiGet.mockReset()
  apiPut.mockReset()
  apiDelete.mockReset()
  apiRaw.mockReset()
  toastAdd.mockReset()
  apiRaw.mockResolvedValue({ ok: true, json: async () => ({ data: { timezone: 'Europe/Madrid', ranges: [] } }) })
  vi.stubGlobal('useAppointmentNotesIndicator', () => ({ has: () => false }))
  vi.stubGlobal('useCalendarBounds', () => ({ compute: async () => ({ startHour: 8, endHour: 21 }) }))
  vi.stubGlobal('useBlockedSegments', () => ({
    compute: async () => [],
    rangesToSegments: () => []
  }))
})

describe('useProfessionalVisits helpers', () => {
  it('computes readable contrast text color for light and dark colors', () => {
    expect(getContrastTextColor('#1d4ed8')).toBe('#ffffff')
    expect(getContrastTextColor('#7c3aed')).toBe('#ffffff')
    expect(getContrastTextColor('#000')).toBe('#ffffff')
    expect(getContrastTextColor('#facc15')).toBe('#0f172a')
    expect(getContrastTextColor('#fde047')).toBe('#0f172a')
    expect(getContrastTextColor('#fff')).toBe('#0f172a')
    expect(getContrastTextColor('not-a-hex')).toBe('#ffffff')
  })

  it('formats optional time ranges cleanly', () => {
    expect(formatVisitTimeRange('09:30:00', '14:00:00')).toBe('09:30–14:00')
    expect(formatVisitTimeRange(null, null)).toBeNull()
    expect(formatVisitTimeRange('09:00', null)).toBeNull()
  })

  it('groups visits by date and filters to visible professionals', () => {
    const visits = [
      makeVisit({ id: 'v1', user_id: 'prof-1', visit_date: '2026-05-04', start_time: '09:30:00', end_time: '14:00:00' }),
      makeVisit({ id: 'v2', user_id: 'prof-2', visit_date: '2026-05-04', start_time: null, end_time: null, note: null }),
      makeVisit({ id: 'v3', user_id: 'prof-hidden', visit_date: '2026-05-05' })
    ]
    const grouped = groupVisitsByDate(visits, professionals)
    expect(Object.keys(grouped)).toEqual(['2026-05-04'])
    expect(grouped['2026-05-04']).toHaveLength(2)
    expect(grouped['2026-05-04']![0]).toMatchObject({
      userId: 'prof-1',
      name: 'Clara Vega',
      color: '#1d4ed8',
      textColor: '#ffffff',
      times: '09:30–14:00',
      note: 'Ortodoncia'
    })
    expect(grouped['2026-05-04']![1]).toMatchObject({
      userId: 'prof-2',
      name: 'Mateo Ríos',
      color: '#facc15',
      textColor: '#0f172a',
      times: null
    })
  })

  it('returns an empty list silently when the API fails', async () => {
    apiGet.mockRejectedValueOnce(new Error('network down'))
    const { fetchVisits } = useProfessionalVisits()
    const result = await fetchVisits({ start: '2026-05-01', end: '2026-05-31' })
    expect(result).toEqual([])
  })
})

describe('ProfessionalVisitDaysModal', () => {
  it('supports multi-selecting and unmarking days in a single batch save', async () => {
    apiGet.mockResolvedValue({
      data: [
        makeVisit({ id: 'existing-1', user_id: 'prof-1', visit_date: '2026-05-06' }),
        makeVisit({ id: 'other-1', user_id: 'prof-2', visit_date: '2026-05-10' })
      ]
    })
    apiPut.mockResolvedValue({ data: [] })

    const wrapper = await mountSuspended(ProfessionalVisitDaysModal, {
      props: {
        open: false,
        professionals,
        initialDate: new Date('2026-05-01T00:00:00')
      },
      global: {
        stubs: {
          UModal: {
            props: ['open'],
            template: '<div v-if="open"><slot name="body" /><slot name="footer" /></div>'
          }
        }
      }
    })

    await wrapper.setProps({ open: true })
    await flushPromises()

    // Unmark existing May 6 and mark May 3, 10, 17, 24
    await wrapper.get('[data-testid="visit-day-2026-05-06"]').trigger('click')
    await wrapper.get('[data-testid="visit-day-2026-05-03"]').trigger('click')
    await wrapper.get('[data-testid="visit-day-2026-05-10"]').trigger('click')
    await wrapper.get('[data-testid="visit-day-2026-05-17"]').trigger('click')
    await wrapper.get('[data-testid="visit-day-2026-05-24"]').trigger('click')

    // Click Save
    await wrapper.get('[data-testid="visit-days-save-btn"]').trigger('click')
    await flushPromises()

    expect(apiPut).toHaveBeenCalledTimes(1)
    expect(apiPut).toHaveBeenCalledWith('/api/v1/agenda/professional-visits', {
      user_id: 'prof-1',
      add_dates: ['2026-05-03', '2026-05-10', '2026-05-17', '2026-05-24'],
      remove_dates: ['2026-05-06'],
      start_time: null,
      end_time: null,
      note: null
    })
    expect(wrapper.emitted('saved')).toHaveLength(1)
    wrapper.unmount()
  })
})

describe('Agenda views render visit badges', () => {
  const weekStart = new Date('2026-05-04T00:00:00')
  const badges = groupVisitsByDate([
    makeVisit({ id: 'v1', user_id: 'prof-1', visit_date: '2026-05-04', start_time: '09:30:00', end_time: '14:00:00' }),
    makeVisit({ id: 'v2', user_id: 'prof-2', visit_date: '2026-05-04', start_time: null, end_time: null })
  ], professionals)

  it('renders solid pills in weekly view headers', async () => {
    const wrapper = await mountSuspended(AppointmentCalendar, {
      props: {
        appointments: [],
        currentWeekStart: weekStart,
        professionals,
        visibleProfessionals: professionals,
        visitBadges: badges
      }
    })
    await flushPromises()
    const pills = wrapper.findAll('[data-testid="week-visit-badge"]')
    expect(pills).toHaveLength(2)
    expect(pills[0]!.text()).toContain('Clara Vega')
    expect(pills[0]!.text()).toContain('09:30–14:00')
    expect(pills[1]!.text()).toContain('Mateo Ríos')
    wrapper.unmount()
  })

  it('renders visit band in daily view only for visiting professionals', async () => {
    const dayBadges = { 'prof-1': badges['2026-05-04']![0]! }
    const wrapper = await mountSuspended(AppointmentDailyView, {
      props: {
        appointments: [],
        currentDate: weekStart,
        professionals,
        visibleProfessionals: professionals,
        visitBadges: dayBadges
      }
    })
    await flushPromises()
    const dailyBadges = wrapper.findAll('[data-testid="daily-visit-badge"]')
    expect(dailyBadges).toHaveLength(1)
    expect(dailyBadges[0]!.text()).toContain('09:30–14:00')
    wrapper.unmount()
  })

  it('renders solid pills in mobile day summary', async () => {
    const wrapper = await mountSuspended(AppointmentMobileDaySummary, {
      props: {
        resourceKind: 'professional',
        resourceId: 'prof-1',
        professionals,
        cabinets: [],
        visitBadges: badges['2026-05-04'],
        summary: { totalFreeMin: 0, nextFreeStart: null, nextFreeDurationMin: null, qualifyingGapsCount: 0 },
        minDurationMin: 20
      }
    })
    const mobileBadges = wrapper.findAll('[data-testid="mobile-visit-badge"]')
    expect(mobileBadges).toHaveLength(2)
    expect(mobileBadges[0]!.text()).toContain('Clara Vega')
    expect(mobileBadges[1]!.text()).toContain('Mateo Ríos')
    wrapper.unmount()
  })
})
