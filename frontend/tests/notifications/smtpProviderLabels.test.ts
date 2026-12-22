import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import NotificationsSettingsPage from '#module-layers/notifications/frontend/pages/settings/notifications.vue'

/**
 * #1741: the email provider select offered "Console (desarrollo)" and
 * "Deshabilitado", and the from-name field had the placeholder
 * "Mi Clinica Dental", whatever the UI language. They must come from
 * i18n keys.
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
// auto-imported there.
vi.stubGlobal('useNotificationSettings', () => ({
  settings: ref(null),
  smtpSettings: ref({ provider: 'smtp', host: 'smtp.example.test', port: 587, use_tls: true, use_ssl: false, has_password: false, is_verified: false }),
  isLoading: ref(false),
  isSaving: ref(false),
  isTesting: ref(false),
  isSmtpLoading: ref(false),
  isSmtpSaving: ref(false),
  isSmtpTesting: ref(false),
  notificationTypes: ref([]),
  fetchSettings: vi.fn(),
  updateSettings: vi.fn(),
  testEmailConnection: vi.fn(),
  fetchSmtpSettings: vi.fn(),
  updateSmtpSettings: vi.fn(),
  testSmtpConnection: vi.fn()
}))
afterAll(() => vi.unstubAllGlobals())

// Shallow stubs drop slots; the SMTP form lives in the modal's content slot.
const SlotStub = (name: string) => defineComponent({
  name,
  setup: (_, { slots }) => () => h('div', [slots.default?.(), slots.content?.()])
})

describe('SMTP settings form strings (#1741)', () => {
  let wrapper: VueWrapper | undefined
  afterEach(() => wrapper?.unmount())

  it('takes the provider labels and the from-name placeholder from i18n', async () => {
    api.get.mockResolvedValue({ data: null })
    wrapper = await mountSuspended(NotificationsSettingsPage, {
      shallow: true,
      global: { stubs: { UModal: SlotStub('UModal'), UCard: SlotStub('UCard'), UFormField: SlotStub('UFormField') } }
    })
    await flushPromises()

    const providerSelect = wrapper.findAllComponents({ name: 'USelect' })
      .find(s => (s.props('items') as { value: string }[] | undefined)?.some(i => i.value === 'console'))
    expect(providerSelect, 'provider select rendered').toBeDefined()
    expect(providerSelect!.props('items')).toEqual([
      { value: 'smtp', label: 'SMTP' },
      { value: 'console', label: 'notifications.smtp.providers.console' },
      { value: 'disabled', label: 'notifications.smtp.providers.disabled' }
    ])

    // The host and from fields show only for the SMTP provider.
    providerSelect!.vm.$emit('update:modelValue', 'smtp')
    await flushPromises()
    const placeholders = wrapper.findAllComponents({ name: 'UInput' }).map(i => i.attributes('placeholder'))
    expect(placeholders).toContain('notifications.smtp.fromNamePlaceholder')
    expect(placeholders).not.toContain('Mi Clinica Dental')
  })
})
