import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import SdiItRecordsPage from '#module-layers/sdi_it/frontend/components/SdiItRecordsPage.vue'

/**
 * #1275: the records page is open to sdi_it.records.read (dentist,
 * receptionist), but /sdi_it/settings needs settings.read (admin only).
 * useApi toasts every 403 even when the caller catches it, so the page must
 * read the transport from /sdi_it/transport, never from /settings.
 */
const { get, granted } = vi.hoisted(() => ({ get: vi.fn(), granted: new Set<string>() }))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), raw: vi.fn() }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('usePermissions', () => () => ({ can: (p: string) => granted.has(p) }))

const SETTINGS_URL = '/api/v1/sdi_it/settings'
const TRANSPORT_URL = '/api/v1/sdi_it/transport'

function respond(url: string) {
  if (url === TRANSPORT_URL) return Promise.resolve({ data: { transport: 'pec' } })
  if (url === SETTINGS_URL) return Promise.reject(Object.assign(new Error('Forbidden'), { statusCode: 403 }))
  return Promise.resolve({ data: [], total: 0 })
}

describe('SDI records page transport (#1275)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    get.mockImplementation(respond)
    granted.clear()
  })
  afterEach(() => wrapper?.unmount())

  it('never requests the admin-only settings', async () => {
    granted.add('sdi_it.records.read')
    wrapper = await mountSuspended(SdiItRecordsPage, { shallow: true })
    await flushPromises()

    expect(get).toHaveBeenCalledWith('/api/v1/sdi_it/records', expect.anything())
    expect(get).not.toHaveBeenCalledWith(SETTINGS_URL)
  })

  it('shows "process now" to a records.manage role when the clinic uses PEC', async () => {
    granted.add('sdi_it.records.read')
    granted.add('sdi_it.records.manage')
    wrapper = await mountSuspended(SdiItRecordsPage, { shallow: true })
    await flushPromises()

    expect(wrapper.find('[icon="i-lucide-send"]').exists()).toBe(true)
  })
})
