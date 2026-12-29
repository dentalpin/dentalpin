import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import notificationsSlots from '#module-layers/notifications/frontend/plugins/slots.client'
import MessagesRolePermissionsCard from '#module-layers/notifications/frontend/components/messages/MessagesRolePermissionsCard.vue'
import PatientConsentStatusCard from '#module-layers/notifications/frontend/components/messages/PatientConsentStatusCard.vue'
import { resolveSlot } from '~~/app/composables/useModuleSlots'
import { PERMISSIONS } from '~~/app/config/permissions'

const { perms, apiGet } = vi.hoisted(() => ({
  perms: {
    isAdmin: true,
    allowed: new Set<string>([
      'notifications.logs.read',
      'notifications.logs.manage',
      'notifications.preferences.read',
      'notifications.preferences.write',
      'admin.roles.read',
      'admin.users.read'
    ])
  },
  apiGet: vi.fn()
}))

mockNuxtImport('usePermissions', () => () => ({
  can: (permission: string) => perms.allowed.has(permission),
  isAdmin: ref(perms.isAdmin)
}))
mockNuxtImport('useApi', () => () => ({
  get: apiGet,
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  del: vi.fn()
}))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params: Record<string, unknown> = {}) =>
    key.replace(/\{(\w+)\}/g, (_, n: string) => String(params[n] ?? '')),
  te: () => true,
  locale: ref('es')
}))

beforeEach(async () => {
  const nuxtApp = useNuxtApp()
  await nuxtApp.runWithContext(() => (notificationsSlots as unknown as (app: unknown) => unknown)(nuxtApp))
  perms.isAdmin = true
  perms.allowed = new Set([
    PERMISSIONS.notifications.logsRead,
    PERMISSIONS.notifications.logsManage,
    PERMISSIONS.notifications.preferencesRead,
    PERMISSIONS.notifications.preferencesWrite,
    PERMISSIONS.admin.rolesRead,
    PERMISSIONS.users.read
  ])
  apiGet.mockReset()
})

afterEach(() => {
  document.body.innerHTML = ''
})

describe('messages module slots, consent panel and role permissions matrix', () => {
  it('registers the patient Messages tab and navigation failed-count overlay gated on logs.read', () => {
    const canAll = () => true
    const canNone = () => false

    const tabs = resolveSlot('patient.detail.tabs', { patientId: 'p1' }, { can: canAll })
    const msgTab = tabs.find(entry => entry.id === 'notifications.patient.messages')
    expect(msgTab).toBeDefined()
    expect(msgTab?.labelKey).toBe('notifications.messages.tabTitle')
    expect(msgTab?.permission).toBe(PERMISSIONS.notifications.logsRead)
    expect(
      resolveSlot('patient.detail.tabs', { patientId: 'p1' }, { can: canNone })
        .some(entry => entry.id === 'notifications.patient.messages')
    ).toBe(false)

    const overlays = resolveSlot('app.overlays', {}, { can: canAll })
    expect(overlays.some(entry => entry.id === 'notifications.navigation-failed-count')).toBe(true)
    expect(
      resolveSlot('app.overlays', {}, { can: canNone })
        .some(entry => entry.id === 'notifications.navigation-failed-count')
    ).toBe(false)
  })

  it('loads patient consent status only when preferences.read is granted', async () => {
    apiGet.mockResolvedValue({
      data: {
        patient_id: 'p1',
        do_not_contact: false,
        has_verified_consents: false,
        channels: [
          { channel: 'email', status: 'allowed', enabled: true, has_contact: true, opt_in_at: null, verified: null, channel_configured: true },
          { channel: 'whatsapp', status: 'unverified_consent', enabled: true, has_contact: true, opt_in_at: null, verified: null, channel_configured: true },
          { channel: 'sms', status: 'missing_contact', enabled: true, has_contact: false, opt_in_at: null, verified: null, channel_configured: false }
        ],
        blocked_types: ['welcome'],
        preferences: { welcome: false },
        preferred_locale: 'es'
      }
    })

    const wrapper = await mountSuspended(PatientConsentStatusCard, { props: { patientId: 'p1' } })
    await flushPromises()
    expect(apiGet).toHaveBeenCalledWith('/api/v1/notifications/patients/p1/consent-status', { errorToast: false })
    expect(wrapper.find('[data-testid="patient-consent-status"]').exists()).toBe(true)
    wrapper.unmount()

    apiGet.mockClear()
    perms.allowed.delete(PERMISSIONS.notifications.preferencesRead)
    const hidden = await mountSuspended(PatientConsentStatusCard, { props: { patientId: 'p1' } })
    await flushPromises()
    expect(apiGet).not.toHaveBeenCalled()
    expect(hidden.find('[data-testid="patient-consent-status"]').exists()).toBe(false)
    hidden.unmount()
  })

  it('loads real role permissions from /api/v1/roles when expanded by admin', async () => {
    apiGet.mockResolvedValue({
      data: [
        {
          id: 'r1',
          name: 'admin',
          is_system: true,
          effective_permissions: ['*']
        },
        {
          id: 'r2',
          name: 'receptionist',
          is_system: true,
          effective_permissions: [
            PERMISSIONS.notifications.preferencesRead,
            PERMISSIONS.notifications.send
          ]
        }
      ]
    })

    const wrapper = await mountSuspended(MessagesRolePermissionsCard)
    await flushPromises()
    expect(apiGet).not.toHaveBeenCalled()

    await wrapper.find('button').trigger('click')
    await flushPromises()
    expect(apiGet).toHaveBeenCalledWith('/api/v1/roles', { errorToast: false })
    expect(wrapper.text()).toContain('settings.roles.admin')
    expect(wrapper.text()).toContain('settings.roles.receptionist')
    // Admin wildcard '*' must resolve to all 4 messaging permissions allowed
    const adminRow = wrapper.findAll('tbody tr')[0]
    expect(adminRow.findAll('[aria-label="notifications.messages.permissions.allowed"]')).toHaveLength(4)
    const recepRow = wrapper.findAll('tbody tr')[1]
    expect(recepRow.findAll('[aria-label="notifications.messages.permissions.allowed"]')).toHaveLength(2)
    wrapper.unmount()
  })
})
