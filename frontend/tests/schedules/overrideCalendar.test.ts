import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import OverrideCalendar from '../../module_layers/schedules/frontend/components/OverrideCalendar.vue'
import ProfessionalSchedulesPage from '../../module_layers/schedules/frontend/components/settings/ProfessionalSchedulesPage.vue'

interface TestOverride {
  id: string
  start_date: string
  end_date: string
  kind: 'unavailable' | 'custom_hours' | 'closed'
  reason: string | null
  shifts: Array<{ start_time: string, end_time: string }>
}

const kindLabels = {
  unavailable: 'Unavailable',
  custom_hours: 'Custom hours',
  closed: 'Closed'
}

const { fetchHours, fetchOverrides, fetchProfessionals, professionals } = vi.hoisted(() => ({
  fetchHours: vi.fn(),
  fetchOverrides: vi.fn(),
  fetchProfessionals: vi.fn(async () => {}),
  professionals: {
    value: [
      { id: 'prof-a', first_name: 'Elena', last_name: 'Navarro' },
      { id: 'prof-b', first_name: 'Marco', last_name: 'Vidal' }
    ]
  }
}))

mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params?: Record<string, unknown>) =>
    params ? `${key}:${JSON.stringify(params)}` : key,
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))

mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useAuth', () => () => ({ user: ref({ id: 'admin-1' }) }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useProfessionals', () => () => ({
  professionals: ref(professionals.value),
  fetchProfessionals
}))

vi.stubGlobal('useProfessionalHours', () => ({
  fetchHours,
  updateHours: vi.fn(),
  fetchOverrides,
  createOverride: vi.fn(),
  updateOverride: vi.fn(),
  deleteOverride: vi.fn()
}))

afterAll(() => {
  vi.unstubAllGlobals()
})

function makeOverride(partial: Partial<TestOverride> & { id: string, start_date: string, end_date: string }): TestOverride {
  return {
    kind: 'unavailable',
    reason: partial.id,
    shifts: [],
    ...partial
  }
}

async function mountCalendar(overrides: TestOverride[], canWrite = true) {
  return mountSuspended(OverrideCalendar, {
    props: {
      overrides,
      canWrite,
      kindLabels
    } as never
  })
}

describe('OverrideCalendar', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date(2026, 5, 15, 12, 0, 0)) // 2026-06-15 local noon
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('shows empty state when there are no overrides at all and hides the past toggle', async () => {
    const wrapper = await mountCalendar([])
    expect(wrapper.text()).toContain('schedules.overrides.noOverrides')
    expect(wrapper.text()).not.toContain('schedules.overrides.noUpcoming')
    expect(wrapper.find('[data-testid="toggle-past-overrides"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="past-overrides"]').exists()).toBe(false)
  })

  it('hides yesterday by default, shows today and an ongoing override started a month ago', async () => {
    const overrides = [
      makeOverride({ id: 'yesterday', start_date: '2026-06-14', end_date: '2026-06-14', reason: 'Yesterday leave' }),
      makeOverride({ id: 'today', start_date: '2026-06-15', end_date: '2026-06-15', reason: 'Today conference' }),
      makeOverride({ id: 'ongoing', start_date: '2026-05-15', end_date: '2026-06-20', reason: 'Ongoing rotation' })
    ]

    const wrapper = await mountCalendar(overrides)

    const upcomingItems = wrapper.findAll('[data-testid="upcoming-overrides"] [data-testid="override-item"]')
    expect(upcomingItems).toHaveLength(2)
    expect(wrapper.text()).toContain('Today conference')
    expect(wrapper.text()).toContain('Ongoing rotation')
    expect(wrapper.text()).not.toContain('Yesterday leave')
    expect(wrapper.find('[data-testid="past-overrides"]').exists()).toBe(false)

    const toggle = wrapper.find('[data-testid="toggle-past-overrides"]')
    expect(toggle.exists()).toBe(true)
    expect(toggle.text()).toContain('schedules.overrides.showPast:{"count":1}')
  })

  it('does not render the past toggle when all overrides are upcoming', async () => {
    const overrides = [
      makeOverride({ id: 'future-1', start_date: '2026-06-20', end_date: '2026-06-21', reason: 'Summer course' })
    ]

    const wrapper = await mountCalendar(overrides)
    expect(wrapper.findAll('[data-testid="upcoming-overrides"] [data-testid="override-item"]')).toHaveLength(1)
    expect(wrapper.find('[data-testid="toggle-past-overrides"]').exists()).toBe(false)
  })

  it('sorts upcoming ascending (nearest first) and past descending (most recent first)', async () => {
    const overrides = [
      makeOverride({ id: 'up-far', start_date: '2026-08-01', end_date: '2026-08-05', reason: 'August holiday' }),
      makeOverride({ id: 'up-near', start_date: '2026-06-16', end_date: '2026-06-16', reason: 'Tomorrow half day' }),
      makeOverride({ id: 'up-ongoing', start_date: '2026-05-20', end_date: '2026-06-18', reason: 'Started last month' }),
      makeOverride({ id: 'past-old', start_date: '2026-01-10', end_date: '2026-01-12', reason: 'January trip' }),
      makeOverride({ id: 'past-mid', start_date: '2026-04-01', end_date: '2026-04-03', reason: 'April congress' }),
      makeOverride({ id: 'past-recent', start_date: '2026-06-10', end_date: '2026-06-14', reason: 'Recent training' })
    ]

    const wrapper = await mountCalendar(overrides)

    const upcomingTexts = wrapper
      .findAll('[data-testid="upcoming-overrides"] [data-testid="override-item"]')
      .map(el => el.text())
    expect(upcomingTexts[0]).toContain('Started last month')
    expect(upcomingTexts[1]).toContain('Tomorrow half day')
    expect(upcomingTexts[2]).toContain('August holiday')

    const toggle = wrapper.find('[data-testid="toggle-past-overrides"]')
    expect(toggle.text()).toContain('schedules.overrides.showPast:{"count":3}')
    await toggle.trigger('click')

    expect(toggle.text()).toContain('schedules.overrides.hidePast')
    const pastSection = wrapper.find('[data-testid="past-overrides"]')
    expect(pastSection.exists()).toBe(true)
    expect(pastSection.text()).toContain('schedules.overrides.pastHeading')

    const pastTexts = pastSection.findAll('[data-testid="override-item"]').map(el => el.text())
    expect(pastTexts).toHaveLength(3)
    expect(pastTexts[0]).toContain('Recent training')
    expect(pastTexts[1]).toContain('April congress')
    expect(pastTexts[2]).toContain('January trip')

    // Toggling again hides the past section
    await toggle.trigger('click')
    expect(wrapper.find('[data-testid="past-overrides"]').exists()).toBe(false)
    expect(toggle.text()).toContain('schedules.overrides.showPast:{"count":3}')
  })

  it('shows noUpcoming message and toggle button when only past overrides exist', async () => {
    const overrides = [
      makeOverride({ id: 'past-1', start_date: '2026-03-01', end_date: '2026-03-02', reason: 'March break' }),
      makeOverride({ id: 'past-2', start_date: '2026-05-01', end_date: '2026-05-02', reason: 'May holiday' })
    ]

    const wrapper = await mountCalendar(overrides)

    expect(wrapper.text()).toContain('schedules.overrides.noUpcoming')
    expect(wrapper.text()).not.toContain('schedules.overrides.noOverrides')
    expect(wrapper.find('[data-testid="upcoming-overrides"]').exists()).toBe(false)

    const toggle = wrapper.find('[data-testid="toggle-past-overrides"]')
    expect(toggle.exists()).toBe(true)
    expect(toggle.text()).toContain('schedules.overrides.showPast:{"count":2}')

    await toggle.trigger('click')
    expect(wrapper.findAll('[data-testid="past-overrides"] [data-testid="override-item"]')).toHaveLength(2)
  })

  it('emits edit and delete with the same payload for a past override', async () => {
    const pastItem = makeOverride({
      id: 'past-edit',
      start_date: '2026-05-01',
      end_date: '2026-05-03',
      reason: 'Past workshop'
    })

    const wrapper = await mountCalendar([pastItem])
    await wrapper.find('[data-testid="toggle-past-overrides"]').trigger('click')

    const pastRow = wrapper.find('[data-testid="past-overrides"] [data-testid="override-item"]')
    await pastRow.find('button[aria-label="common.edit"]').trigger('click')
    await pastRow.find('button[aria-label="common.delete"]').trigger('click')

    expect(wrapper.emitted('edit')).toEqual([[pastItem]])
    expect(wrapper.emitted('delete')).toEqual([[pastItem]])
  })

  it('uses local calendar date near midnight instead of UTC toISOString()', async () => {
    // Local time is 2026-06-15 00:15:00; simulate a UTC-behind mismatch where
    // toISOString() would report the previous day (2026-06-14T22:15:00.000Z).
    vi.setSystemTime(new Date(2026, 5, 15, 0, 15, 0))
    const isoSpy = vi.spyOn(Date.prototype, 'toISOString').mockReturnValue('2026-06-14T22:15:00.000Z')

    const overrides = [
      makeOverride({ id: 'june-14', start_date: '2026-06-14', end_date: '2026-06-14', reason: 'June 14 past' }),
      makeOverride({ id: 'june-15', start_date: '2026-06-15', end_date: '2026-06-15', reason: 'June 15 today' })
    ]

    const wrapper = await mountCalendar(overrides)

    const upcomingItems = wrapper.findAll('[data-testid="upcoming-overrides"] [data-testid="override-item"]')
    expect(upcomingItems).toHaveLength(1)
    expect(upcomingItems[0]!.text()).toContain('June 15 today')
    expect(wrapper.text()).not.toContain('June 14 past')
    expect(isoSpy).not.toHaveBeenCalled()
  })
})

describe('ProfessionalSchedulesPage past-overrides reset on professional switch', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date(2026, 5, 15, 12, 0, 0))
    fetchHours.mockReset()
    fetchOverrides.mockReset()
    fetchProfessionals.mockClear()

    fetchHours.mockResolvedValue({ id: 'h-1', days: [] })
    fetchOverrides.mockImplementation(async (profId: string) => [
      makeOverride({
        id: `${profId}-past`,
        start_date: '2026-05-01',
        end_date: '2026-05-02',
        reason: `Past for ${profId}`
      }),
      makeOverride({
        id: `${profId}-future`,
        start_date: '2026-07-01',
        end_date: '2026-07-02',
        reason: `Future for ${profId}`
      })
    ])
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('hides past overrides again when switching to another professional', async () => {
    const USelectStub = defineComponent({
      name: 'USelect',
      props: {
        modelValue: { type: String, default: undefined },
        items: { type: Array, default: () => [] }
      },
      emits: ['update:modelValue'],
      setup(props, { emit }) {
        return () =>
          h(
            'select',
            {
              'data-testid': 'professional-select',
              'value': props.modelValue ?? '',
              'onChange': (e: Event) => emit('update:modelValue', (e.target as HTMLSelectElement).value)
            },
            (props.items as Array<{ label: string, value: string }>).map(item =>
              h('option', { value: item.value }, item.label)
            )
          )
      }
    })

    const wrapper = await mountSuspended(ProfessionalSchedulesPage, {
      global: {
        components: {
          OverrideCalendar,
          WeeklyShiftGrid: defineComponent({ name: 'WeeklyShiftGrid', setup: () => () => h('div') })
        },
        stubs: {
          USelect: USelectStub,
          WeeklyShiftGrid: true,
          UModal: true
        }
      }
    })
    await flushPromises()

    const select = wrapper.find('[data-testid="professional-select"]')
    await select.setValue('prof-a')
    await flushPromises()

    // Open past overrides for professional A
    const toggleA = wrapper.find('[data-testid="toggle-past-overrides"]')
    expect(toggleA.exists()).toBe(true)
    await toggleA.trigger('click')
    expect(wrapper.find('[data-testid="past-overrides"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Past for prof-a')

    // Switch to professional B — past overrides must start collapsed again
    await select.setValue('prof-b')
    await flushPromises()

    expect(wrapper.find('[data-testid="past-overrides"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Future for prof-b')
    expect(wrapper.text()).not.toContain('Past for prof-b')
    expect(wrapper.find('[data-testid="toggle-past-overrides"]').text()).toContain(
      'schedules.overrides.showPast:{"count":1}'
    )
  })
})
