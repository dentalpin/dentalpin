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
const { api, canPermission } = vi.hoisted(() => ({
  api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() },
  canPermission: vi.fn(() => true)
}))

mockNuxtImport('useApi', () => () => api)
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('usePermissions', () => () => ({
  can: canPermission,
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
    notificationTypes: ref([
      { key: 'appointment_reminder', supportsHoursBefore: true },
      { key: 'recall_reminder', label: 'Recall', supportsHoursBefore: false }
    ]),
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

// The "hours / open days before" selector; the number input in the sentence shares its label.
const modeSelect = (w: VueWrapper) =>
  w.findAllComponents({ name: 'USelect' }).find(c => c.attributes('aria-label') === 'notifications.reminderMode')

const saveButton = (w: VueWrapper) =>
  w.findAllComponents({ name: 'UButton' }).find(b => b.props('icon') === 'i-lucide-save')

describe('notification settings with a disconnected channel (#1532)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    vi.clearAllMocks()
    canPermission.mockReturnValue(true)
  })
  afterEach(() => wrapper?.unmount())

  it('defaults the quote online link switch to on and saves disabling it without clobbering reminders', async () => {
    respond({
      available_channels: ['email'],
      preferred_channel: 'email',
      manual_channels: ['email'],
      settings: { appointment_reminder: { enabled: true, auto_send: true, hours_before: 48 } }
    })
    wrapper = await mountPage()
    const toggle = wrapper.findAllComponents({ name: 'USwitch' })
      .find(c => c.props('label') === 'notifications.budgetPublicLink')
    expect(toggle?.props('modelValue')).toBe(true)
    expect(toggle?.props('disabled')).toBe(false)
    toggle!.vm.$emit('update:modelValue', false)
    await flushPromises()
    saveButton(wrapper)!.vm.$emit('click')
    await flushPromises()
    expect(api.put.mock.calls[0]![1].settings).toMatchObject({
      appointment_reminder: { hours_before: 48 },
      budget_public_link: { enabled: false }
    })
    expect(toggle?.props('modelValue')).toBe(false)
  })

  it('loads the quote online link switch as off when disabled and gates editing on settings.write', async () => {
    canPermission.mockImplementation((perm: string) => perm !== 'notifications.settings.write')
    respond({
      available_channels: ['email'],
      preferred_channel: 'email',
      manual_channels: ['email'],
      settings: { budget_public_link: { enabled: false } }
    })
    wrapper = await mountPage()
    const toggle = wrapper.findAllComponents({ name: 'USwitch' })
      .find(c => c.props('label') === 'notifications.budgetPublicLink')
    expect(toggle?.props('modelValue')).toBe(false)
    expect(toggle?.props('disabled')).toBe(true)
  })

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

  it('saves the appointment consent switch alongside the existing channel settings', async () => {
    respond({
      available_channels: ['email'],
      preferred_channel: 'email',
      manual_channels: ['email']
    })
    wrapper = await mountPage()
    const toggle = wrapper.findAllComponents({ name: 'USwitch' })
      .find(c => c.props('label') === 'notifications.careWithoutConsent.label')
    expect(toggle?.props('modelValue')).toBe(false)
    toggle!.vm.$emit('update:modelValue', true)
    await flushPromises()
    saveButton(wrapper)!.vm.$emit('click')
    await flushPromises()
    expect(api.put.mock.calls[0]![1]).toMatchObject({
      care_without_consent: true,
      manual_channels: ['email']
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
    expect(wrapper.text()).not.toContain('notifications.openDaysHint')
    expect(modeSelect(wrapper)).toBeUndefined()
    expect(wrapper.findAllComponents({ name: 'UInput' }).some(input => input.props('modelValue') === 12)).toBe(true)
    saveButton(wrapper)!.vm.$emit('click')
    await flushPromises()
    expect(api.put.mock.calls[0]![1]).toMatchObject({
      settings: { appointment_reminder: { reminder_mode: 'hours', hours_before: 12 } }
    })
    wrapper.unmount()
  })

  it('shows the hint only while open days are selected', async () => {
    respond({ open_days_status: 'available' })
    const wrapper = await mountPage()
    const selector = modeSelect(wrapper)!
    expect(wrapper.text()).not.toContain('notifications.openDaysHint')
    selector.vm.$emit('update:modelValue', 'open_days')
    await flushPromises()
    expect(wrapper.text()).toContain('notifications.openDaysHint')
    selector.vm.$emit('update:modelValue', 'hours')
    await flushPromises()
    expect(wrapper.text()).not.toContain('notifications.openDaysHint')
    wrapper.unmount()
  })

  it('opens the folded fallback hours by itself when the stored value is invalid, so it can be fixed', async () => {
    respond({
      open_days_status: 'available',
      settings: { appointment_reminder: { reminder_mode: 'open_days', hours_before: 12.5 } }
    })
    const wrapper = await mountPage()
    const input = (label: string) =>
      wrapper.findAllComponents({ name: 'UInput' }).find(i => i.attributes('aria-label') === label)
    // The fallback hours are shown without a click because 12.5 cannot be saved.
    expect(input('notifications.fallbackIntro')).toBeDefined()
    // Editing the day count makes the form dirty; Save stays off while the legacy hours are invalid.
    input('notifications.reminderMode')!.vm.$emit('update:modelValue', '2')
    await flushPromises()
    expect(saveButton(wrapper)!.props('disabled')).toBe(true)
    input('notifications.fallbackIntro')!.vm.$emit('update:modelValue', 12)
    await flushPromises()
    expect(saveButton(wrapper)!.props('disabled')).toBe(false)
    saveButton(wrapper)!.vm.$emit('click')
    await flushPromises()
    expect(api.put.mock.calls[0]![1]).toMatchObject({
      settings: { appointment_reminder: { reminder_mode: 'open_days', open_days_before: 2, hours_before: 12 } }
    })
    wrapper.unmount()
  })

  it('keeps the fallback hours folded in open-days mode while the stored value is valid', async () => {
    respond({
      open_days_status: 'available',
      settings: { appointment_reminder: { reminder_mode: 'open_days', hours_before: 12 } }
    })
    const wrapper = await mountPage()
    expect(wrapper.findAllComponents({ name: 'UInput' }).some(i => i.attributes('aria-label') === 'notifications.fallbackIntro')).toBe(false)
    // A link-style button opens it; shallow stubs drop its label.
    expect(wrapper.findAllComponents({ name: 'UButton' }).some(b => b.props('variant') === 'link')).toBe(true)
    wrapper.unmount()
  })
})

describe('recall timing', () => {
  beforeEach(() => vi.clearAllMocks())

  it('defaults to creation and saves the selected lead without disturbing other settings', async () => {
    respond({ settings: { appointment_reminder: { hours_before: 48 } } })
    const wrapper = await mountPage()
    const select = wrapper.findAllComponents({ name: 'USelect' })
      .find(c => ['Recall', 'notifications.types.recall_reminder'].includes(c.attributes('aria-label')))!
    expect(select.props('modelValue')).toBe(0)
    const options = select.props('items').flat()
    expect(options[1].value).toBe(14)
    expect(options.map((item: { value: number }) => item.value).sort((a: number, b: number) => a - b))
      .toEqual(Array.from({ length: 61 }, (_, i) => i))
    select.vm.$emit('update:modelValue', 14)
    await flushPromises()
    saveButton(wrapper)!.vm.$emit('click')
    await flushPromises()
    expect(api.put.mock.calls[0]![1].settings).toMatchObject({
      appointment_reminder: { hours_before: 48 },
      recall_reminder: { recall_mode: 'before_due', days_before: 14 }
    })
    expect(select.props('modelValue')).toBe(14)
    select.vm.$emit('update:modelValue', 0)
    await flushPromises()
    saveButton(wrapper)!.vm.$emit('click')
    await flushPromises()
    expect(api.put.mock.calls[1]![1].settings.recall_reminder.recall_mode).toBe('created')
    wrapper.unmount()
  })
})
