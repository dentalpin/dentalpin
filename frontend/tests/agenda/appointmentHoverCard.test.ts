import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import type { Appointment } from '~~/app/types'
import AppointmentCalendar from '../../module_layers/agenda/frontend/components/clinical/AppointmentCalendar.vue'
import AppointmentDailyView from '../../module_layers/agenda/frontend/components/clinical/AppointmentDailyView.vue'
import { HOVER_CARD_DELAY_MS } from '#module-layers/agenda/frontend/composables/useAppointmentHoverCard'
import { useAppointmentHoverNotes } from '#module-layers/agenda/frontend/composables/useAppointmentHoverNotes'

const { get } = vi.hoisted(() => ({
  get: vi.fn(async (url: string) => {
    if (url.startsWith('/api/v1/clinical_notes/notes')) {
      return {
        data: [
          {
            id: 'n1',
            clinic_id: 'c1',
            note_type: 'appointment_clinical',
            owner_type: 'appointment',
            owner_id: 'apt-1',
            author_id: 'u1',
            body: 'Paciente refiere sensibilidad leve en molar superior derecho tras la última revisión.',
            created_at: '2026-12-09T09:00:00Z',
            updated_at: '2026-12-09T09:00:00Z'
          }
        ]
      }
    }
    return { data: [] }
  })
}))

const grantedPermissions = ref<Set<string>>(new Set(['patients.read', 'agenda.cabinets.read', 'clinical_notes.notes.read']))

mockNuxtImport('useApi', () => () => ({
  get,
  post: vi.fn(async () => ({ data: [] })),
  patch: vi.fn(),
  put: vi.fn(),
  del: vi.fn(),
  raw: vi.fn()
}))

mockNuxtImport('usePermissions', () => () => ({
  can: (perm: string) => grantedPermissions.value.has(perm),
  canAny: (perms: string[]) => perms.some(p => grantedPermissions.value.has(p)),
  isAdmin: computed(() => false)
}))

function makeApt(overrides: Partial<Appointment> = {}): Appointment {
  return {
    id: 'apt-1',
    clinic_id: 'c1',
    patient_id: 'p1',
    professional_id: 'u1',
    cabinet: 'Gabinete 2',
    cabinet_id: 'cab-2',
    cabinet_assigned_at: null,
    cabinet_assigned_by: null,
    start_time: '2026-12-09T10:00:00+01:00',
    end_time: '2026-12-09T10:45:00+01:00',
    treatment_type: 'Limpieza dental',
    status: 'confirmed',
    current_status_since: '2026-12-09T08:00:00Z',
    created_at: '2026-12-09T08:00:00Z',
    updated_at: '2026-12-09T08:00:00Z',
    treatments: [
      {
        id: 't1',
        planned_item_id: 'pi1',
        planned_item_status: 'pending',
        catalog_item_id: 'cat1',
        internal_code: 'PRO-01',
        names: { es: 'Profilaxis', en: 'Prophylaxis' },
        tooth_number: 16,
        is_global: false,
        completed_in_appointment: false
      }
    ],
    patient: {
      id: 'p1',
      first_name: 'Lucia',
      last_name: 'Mendez',
      phone: '+34 612 345 678'
    },
    ...overrides
  } as unknown as Appointment
}

const weekStart = new Date('2026-12-07T00:00:00')
const wednesday = new Date('2026-12-09T00:00:00')
const professionals = [{ id: 'u1', first_name: 'Dr. Marcos', last_name: 'Vega', color: '#10B981' }]
const cabinets = [{ name: 'Gabinete 2', color: '#2563EB' }]

let hasNotesIds = new Set<string>()
let isTouchMedia = false
const mountedWrappers: VueWrapper[] = []

async function mountComponent<T extends Parameters<typeof mountSuspended>[0]>(
  comp: T,
  options: Parameters<typeof mountSuspended>[1]
) {
  const wrapper = await mountSuspended(comp, options)
  mountedWrappers.push(wrapper)
  return wrapper
}

beforeEach(() => {
  vi.useFakeTimers()
  get.mockClear()
  hasNotesIds = new Set(['apt-1'])
  isTouchMedia = false
  grantedPermissions.value = new Set(['patients.read', 'agenda.cabinets.read', 'clinical_notes.notes.read'])

  vi.stubGlobal('useAppointmentNotesIndicator', () => ({
    has: (id: string | null | undefined) => Boolean(id && hasNotesIds.has(id))
  }))
  vi.stubGlobal('useCalendarBounds', () => ({ compute: async () => ({ startHour: 8, endHour: 21 }) }))
  vi.stubGlobal('useBlockedSegments', () => ({
    compute: async () => [],
    rangesToSegments: () => []
  }))

  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(900)
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(900)

  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: vi.fn((query: string) => ({
      matches: isTouchMedia && (query.includes('hover: none') || query.includes('pointer: coarse')),
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn()
    }))
  })

  useAppointmentHoverNotes().clearCache()
})

afterEach(() => {
  while (mountedWrappers.length > 0) {
    mountedWrappers.pop()?.unmount()
  }
  vi.useRealTimers()
  vi.restoreAllMocks()
})

function findHoverCard(): HTMLElement | null {
  return document.body.querySelector('[data-testid="appointment-hover-card"]')
}

describe('appointment hover card (#1633)', () => {
  it('appears after 300ms hover with patient, time, duration, professional, cabinet, phone, treatments, status and notes', async () => {
    const apt = makeApt()
    const wrapper = await mountComponent(AppointmentCalendar, {
      props: {
        appointments: [apt],
        professionals,
        cabinets,
        currentWeekStart: weekStart
      }
    })
    await flushPromises()

    const card = wrapper.find('[data-testid="agenda-appointment-card"]')
    await card.trigger('mouseenter')

    // Not visible before the 300ms delay
    vi.advanceTimersByTime(HOVER_CARD_DELAY_MS - 50)
    await flushPromises()
    expect(findHoverCard()).toBeNull()

    // Visible after 300ms
    vi.advanceTimersByTime(60)
    await flushPromises()

    const hoverEl = findHoverCard()
    expect(hoverEl).not.toBeNull()
    expect(hoverEl!.textContent).toContain('Lucia Mendez')
    expect(hoverEl!.textContent).toContain('10:00–10:45')
    expect(hoverEl!.textContent).toContain('45 min')
    expect(hoverEl!.textContent).toContain('Dr. Marcos Vega')
    expect(hoverEl!.textContent).toContain('Gabinete 2')
    expect(hoverEl!.textContent).toContain('+34 612 345 678')
    expect(hoverEl!.textContent).toContain('Limpieza dental')
    expect(hoverEl!.textContent).toContain('Paciente refiere sensibilidad leve')

    // Closes on mouseleave
    await card.trigger('mouseleave')
    await flushPromises()
    expect(findHoverCard()).toBeNull()
  })

  it('fetches notes lazily once per appointment id and only when indicator + clinical_notes.notes.read are both satisfied', async () => {
    const apt = makeApt()
    const wrapper = await mountComponent(AppointmentDailyView, {
      props: {
        appointments: [apt],
        professionals,
        currentDate: wednesday
      }
    })
    await flushPromises()

    const card = wrapper.find('[data-testid="agenda-appointment-card"]')

    // 1st hover -> fetches notes once
    await card.trigger('mouseenter')
    vi.advanceTimersByTime(HOVER_CARD_DELAY_MS + 10)
    await flushPromises()

    const noteCalls = () => get.mock.calls.filter(([u]) => String(u).includes('/api/v1/clinical_notes/notes'))
    expect(noteCalls()).toHaveLength(1)
    expect(String(noteCalls()[0]![0])).toContain('owner_type=appointment')
    expect(String(noteCalls()[0]![0])).toContain('owner_id=apt-1')

    // Leave and hover again -> served from cache, no second HTTP request
    await card.trigger('mouseleave')
    await flushPromises()
    await card.trigger('mouseenter')
    vi.advanceTimersByTime(HOVER_CARD_DELAY_MS + 10)
    await flushPromises()
    expect(noteCalls()).toHaveLength(1)
    await card.trigger('mouseleave')
    await flushPromises()

    // Clear cache and revoke permission -> must NOT fetch notes and hides phone/cabinet when lacking perms
    useAppointmentHoverNotes().clearCache()
    get.mockClear()
    grantedPermissions.value = new Set()

    await card.trigger('mouseenter')
    vi.advanceTimersByTime(HOVER_CARD_DELAY_MS + 10)
    await flushPromises()

    expect(noteCalls()).toHaveLength(0)
    const hoverEl = findHoverCard()
    expect(hoverEl).not.toBeNull()
    expect(hoverEl!.querySelector('[data-testid="hover-card-phone"]')).toBeNull()
    expect(hoverEl!.querySelector('[data-testid="hover-card-cabinet"]')).toBeNull()
    expect(hoverEl!.querySelector('[data-testid="hover-card-notes"]')).toBeNull()
    await card.trigger('mouseleave')
    await flushPromises()

    // With permission restored but indicator=false -> must NOT fetch notes
    grantedPermissions.value = new Set(['patients.read', 'agenda.cabinets.read', 'clinical_notes.notes.read'])
    hasNotesIds = new Set()

    await card.trigger('mouseenter')
    vi.advanceTimersByTime(HOVER_CARD_DELAY_MS + 10)
    await flushPromises()
    expect(noteCalls()).toHaveLength(0)
  })

  it('stays hidden while dragging/resizing and closes on scroll', async () => {
    const apt = makeApt()
    const wrapper = await mountComponent(AppointmentCalendar, {
      props: {
        appointments: [apt],
        professionals,
        cabinets,
        currentWeekStart: weekStart
      }
    })
    await flushPromises()

    const card = wrapper.find('[data-testid="agenda-appointment-card"]')

    // Start hovering, then start drag before 300ms -> never opens
    await card.trigger('mouseenter')
    vi.advanceTimersByTime(150)
    await card.trigger('mousedown', { clientX: 0, clientY: 100 })
    vi.advanceTimersByTime(300)
    await flushPromises()
    expect(findHoverCard()).toBeNull()

    // End drag, hover to open, then scroll -> closes immediately
    document.dispatchEvent(new MouseEvent('mouseup'))
    await flushPromises()

    await card.trigger('mouseenter')
    vi.advanceTimersByTime(HOVER_CARD_DELAY_MS + 10)
    await flushPromises()
    expect(findHoverCard()).not.toBeNull()

    window.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(findHoverCard()).toBeNull()
  })

  it('does not render on touch devices while preserving tap-to-open', async () => {
    isTouchMedia = true
    const apt = makeApt()
    const wrapper = await mountComponent(AppointmentCalendar, {
      props: {
        appointments: [apt],
        professionals,
        cabinets,
        currentWeekStart: weekStart
      }
    })
    await flushPromises()

    const card = wrapper.find('[data-testid="agenda-appointment-card"]')
    await card.trigger('mouseenter')
    vi.advanceTimersByTime(HOVER_CARD_DELAY_MS + 100)
    await flushPromises()

    expect(findHoverCard()).toBeNull()

    // Tap still emits appointment-click
    await card.trigger('click')
    expect(wrapper.emitted('appointment-click')?.[0]?.[0]).toMatchObject({ id: 'apt-1' })
  })
})
