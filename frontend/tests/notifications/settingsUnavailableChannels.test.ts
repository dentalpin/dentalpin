import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import NotificationsSettingsPage from '#module-layers/notifications/frontend/pages/settings/notifications.vue'

/**
 * #1532: a channel stored while WhatsApp or SMS was connected stayed in
 * the form after it was disconnected, and every save sent it back. The
 * PUT rejects an unavailable channel (422), so the page could no longer
 * be saved. On load the page must keep only available channels.
 */
const { api } = vi.hoisted(() => ({
  api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }
}))

mockNuxtImport('useApi', () => () => api)
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('usePermissions', () => () => ({
  can: () => true,
  canAny: () => true,
  canAll: () => true,
  isAdmin: ref(true)
}))
mockNuxtImport('useAuth', () => () => ({ user: ref({ email: 'admin@example.test' }) }))

// CI runs without module layers, so the layer composable is not
// auto-imported there; this stub hits the same mocked useApi URLs as the
// real one (which is used instead when the layers are registered).
vi.stubGlobal('useNotificationSettings', () => {
  const settings = ref<Record<string, unknown> | null>(null)
  return {
    settings,
    smtpSettings: ref(null),
    isLoading: ref(false),
    isSaving: ref(false),
    isTesting: ref(false),
    isSmtpLoading: ref(false),
    isSmtpSaving: ref(false),
    isSmtpTesting: ref(false),
    notificationTypes: ref([{ key: 'appointment_reminder', supportsHoursBefore: true }]),
    fetchSettings: async () => {
      settings.value = (await api.get('/api/v1/notifications/settings', { errorToast: false })).data
    },
    updateSettings: async (data: unknown) => {
      settings.value = (await api.put('/api/v1/notifications/settings', data, { errorToast: false })).data
      return true
    },
    testEmailConnection: vi.fn(),
    fetchSmtpSettings: vi.fn(),
    updateSmtpSettings: vi.fn(),
    testSmtpConnection: vi.fn()
  }
})
afterAll(() => vi.unstubAllGlobals())

const stored = {
  id: 's-1',
  clinic_id: 'c-1',
  fallback_enabled: true,
  sms_daily_limit: 100,
  settings: {},
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z'
}

function respond(data: Record<string, unknown>) {
  api.get.mockImplementation((url: string) =>
    Promise.resolve(url === '/api/v1/notifications/settings' ? { data: { ...stored, ...data } } : { data: null })
  )
  api.put.mockImplementation((_url: string, body: Record<string, unknown>) =>
    Promise.resolve({ data: { ...stored, ...data, ...body } })
  )
}

// Shallow stubs drop slots; the channel controls live in these slots.
const SlotStub = (name: string) => defineComponent({ name, setup: (_, { slots }) => () => h('div', slots.default?.()) })

async function mountPage() {
  const w = await mountSuspended(NotificationsSettingsPage, {
    shallow: true,
    global: { stubs: { UCard: SlotStub('UCard'), UFormField: SlotStub('UFormField') } }
  })
  await flushPromises()
  return w
}

function manualCheckbox(w: VueWrapper, label: string) {
  const box = w.findAllComponents({ name: 'UCheckbox' }).find(c => c.props('label') === label)
  if (!box) throw new Error(`No checkbox ${label}`)
  return box
}

const saveButton = (w: VueWrapper) =>
  w.findAllComponents({ name: 'UButton' }).find(b => b.props('icon') === 'i-lucide-save')

describe('notification settings with a disconnected channel (#1532)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => vi.clearAllMocks())
  afterEach(() => wrapper?.unmount())

  it('opts into appointment calendars without replacing reminder settings', async () => {
    respond({
      available_channels: ['email'],
      preferred_channel: 'email',
      manual_channels: ['email'],
      settings: { appointment_reminder: { enabled: true, auto_send: true, hours_before: 48 } }
    })
    wrapper = await mountPage()
    const toggle = wrapper.findAllComponents({ name: 'USwitch' })
      .find(c => c.props('label') === 'notifications.appointmentCalendar')
    expect(toggle?.props('modelValue')).toBe(false)
    toggle!.vm.$emit('update:modelValue', true)
    await flushPromises()
    saveButton(wrapper)!.vm.$emit('click')
    await flushPromises()
    expect(api.put.mock.calls[0]![1].settings).toMatchObject({
      appointment_reminder: { hours_before: 48 },
      appointment_calendar: { enabled: true }
    })
    expect(toggle?.props('modelValue')).toBe(true)
  })

  it('unticks an unavailable manual channel, falls back to email and saves only available channels', async () => {
    respond({
      available_channels: ['email'],
      preferred_channel: 'whatsapp',
      manual_channels: ['email', 'whatsapp', 'sms']
    })
    wrapper = await mountPage()

    expect(manualCheckbox(wrapper, 'notifications.channels.whatsapp').props('modelValue')).toBe(false)
    expect(manualCheckbox(wrapper, 'notifications.channels.sms').props('modelValue')).toBe(false)
    expect(manualCheckbox(wrapper, 'notifications.channels.email').props('modelValue')).toBe(true)
    expect(wrapper.findComponent({ name: 'USelect' }).props('modelValue')).toBe('email')

    // The form differs from what is stored, so Save is offered.
    const save = saveButton(wrapper)
    expect(save, 'Save button shown').toBeDefined()
    save!.vm.$emit('click')
    await flushPromises()

    expect(api.put).toHaveBeenCalledTimes(1)
    expect(api.put.mock.calls[0]![1]).toMatchObject({
      preferred_channel: 'email',
      manual_channels: ['email']
    })
  })

  it('keeps channels that are still available and offers no save', async () => {
    respond({
      available_channels: ['email', 'whatsapp'],
      preferred_channel: 'whatsapp',
      manual_channels: ['email', 'whatsapp']
    })
    wrapper = await mountPage()

    expect(manualCheckbox(wrapper, 'notifications.channels.whatsapp').props('modelValue')).toBe(true)
    expect(wrapper.findComponent({ name: 'USelect' }).props('modelValue')).toBe('whatsapp')
    expect(saveButton(wrapper)).toBeUndefined()
  })
})

describe('open-day reminder availability', () => {
  beforeEach(() => vi.clearAllMocks())

  it.each([
    ['schedules_unavailable', 'missingSchedules'],
    ['no_weekly_hours', 'missingHours']
  ])('shows the hours fallback when %s', async (status, warning) => {
    respond({
      open_days_status: status,
      settings: { appointment_reminder: { reminder_mode: 'open_days', hours_before: 12 } }
    })
    const wrapper = await mountPage()
    expect(wrapper.text()).toContain('notifications.' + warning)
    expect(wrapper.find('[aria-label="notifications.reminderMode"]').exists()).toBe(false)
    expect(wrapper.findAllComponents({ name: 'UInput' }).some(input => input.props('modelValue') === 12)).toBe(true)
    saveButton(wrapper)!.vm.$emit('click')
    await flushPromises()
    expect(api.put.mock.calls[0]![1]).toMatchObject({
      settings: { appointment_reminder: { reminder_mode: 'hours', hours_before: 12 } }
    })
    wrapper.unmount()
  })

  it('offers open days only with a weekly calendar', async () => {
    respond({ open_days_status: 'available' })
    const wrapper = await mountPage()
    expect(wrapper.find('[aria-label="notifications.reminderMode"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('keeps the hours input reachable in open-days mode, so a legacy value can be fixed', async () => {
    respond({
      open_days_status: 'available',
      settings: { appointment_reminder: { reminder_mode: 'open_days', hours_before: 12.5 } }
    })
    const wrapper = await mountPage()
    const hours = () => wrapper.findAllComponents({ name: 'UInput' }).find(input => input.attributes('aria-invalid') !== undefined)
    // The fallback lead time is shown while open days is selected.
    expect(hours()).toBeDefined()
    expect(wrapper.text()).toContain('notifications.hoursBeforeFallback')
    // Editing the day count makes the form dirty; Save stays off while the legacy hours are invalid.
    const days = wrapper.findAllComponents({ name: 'UInput' }).find(input => input.attributes('aria-label') === 'notifications.byOpenDays')!
    days.vm.$emit('update:modelValue', '2')
    await flushPromises()
    expect(saveButton(wrapper)!.props('disabled')).toBe(true)
    hours()!.vm.$emit('update:modelValue', 12)
    await flushPromises()
    expect(saveButton(wrapper)!.props('disabled')).toBe(false)
    saveButton(wrapper)!.vm.$emit('click')
    await flushPromises()
    expect(api.put.mock.calls[0]![1]).toMatchObject({
      settings: { appointment_reminder: { reminder_mode: 'open_days', hours_before: 12 } }
    })
    wrapper.unmount()
  })
})
