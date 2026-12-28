import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { VueWrapper } from '@vue/test-utils'
import RequestsPage from '#module-layers/online_booking/frontend/pages/online-booking/index.vue'

const { get, post, put, del } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, post, put, del }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useClinic', () => () => ({ currentClinic: ref({ id: 'clinic-1', timezone: 'Europe/Madrid' }) }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))

const base = {
  status: 'confirmed', start_time: '2030-01-07T09:00:00Z', end_time: '2030-01-07T09:30:00Z',
  default_duration_minutes: 30, reason: 'checkup'
}
const web = { ...base, id: 'web-1', contact_name: 'Web Person', contact_email: 'synthetic@example.com', contact_phone: '+34600000001', source: 'web' }
const phone = { ...base, id: 'phone-1', contact_name: 'Phone Person', contact_email: null, contact_phone: '+34600000002', source: 'phone' }
const ENDPOINT = '/api/v1/online_booking/integration/clinic-1/requests'
const INTEGRATION = '/api/v1/online_booking/settings/integration'

function clickByText(wrapper: VueWrapper, text: string) {
  const button = wrapper.findAll('button').find(element => element.text().includes(text))
  expect(button, `missing button ${text}`).toBeDefined()
  return button!.trigger('click')
}

describe('online booking integration entry', () => {
  let wrapper: VueWrapper | undefined
  let hasSecret = false
  beforeEach(() => {
    hasSecret = false
    for (const mock of [get, post, put, del]) mock.mockReset()
    get.mockImplementation(async (url: string) => {
      if (url === '/api/v1/online_booking/settings') return { data: { enabled: false, slot_minutes: 30, window_days: 30, min_notice_minutes: 60, public_url: null, professional_id: null, reasons: [], accent_color: null, title_es: null, intro_es: null, title_en: null, intro_en: null } }
      if (url === INTEGRATION) return { data: { has_secret: hasSecret, endpoint_path: ENDPOINT, secret: null } }
      if (url === '/api/v1/settings/online_booking') return { data: { values: Object.fromEntries(['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'].map(day => [`latest_start_${day}_minutes`, null])) } }
      if (url === '/api/v1/auth/professionals') return { data: [] }
      return { data: [web, phone], page: 1, page_size: 50, total: 2 }
    })
    post.mockImplementation(async () => {
      hasSecret = true
      return { data: { has_secret: true, endpoint_path: ENDPOINT, secret: 'obk_synthetic-secret' } }
    })
    del.mockResolvedValue({ data: { has_secret: false, endpoint_path: ENDPOINT, secret: null } })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
  })
  afterEach(() => {
    wrapper?.unmount()
    vi.restoreAllMocks()
  })

  it('labels requests that did not come from the public page', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Phone Person'))
    const badges = wrapper.findAll('[data-testid="source-badge"]')
    expect(badges).toHaveLength(1)
    expect(badges[0]!.text()).toBe('onlineBooking.source.phone')
  })

  it('warns that a rejection without email is not sent', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Phone Person'))
    const reject = wrapper.findAll('button').filter(element => element.text() === 'onlineBooking.reject')
    await reject[0]!.trigger('click')
    expect(wrapper.find('[data-testid="reject-no-email"]').exists()).toBe(false)
    await reject[1]!.trigger('click')
    expect(wrapper.find('[data-testid="reject-no-email"]').exists()).toBe(true)
  })

  it('generates the secret, shows it once and closes the access', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Phone Person'))
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="integration-address"]').exists()).toBe(true))
    expect(wrapper.find('[data-testid="integration-address"]').text()).toContain(ENDPOINT)
    expect(wrapper.text()).toContain('onlineBooking.integration.inactive')
    expect(wrapper.find('[data-testid="integration-secret"]').exists()).toBe(false)

    await wrapper.find('[data-testid="integration-generate"]').trigger('click')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="integration-secret"]').exists()).toBe(true))
    expect(post).toHaveBeenCalledWith(`${INTEGRATION}/secret`, {}, expect.anything())
    // First generation replaces nothing: no confirmation asked.
    expect(window.confirm).not.toHaveBeenCalled()
    expect((wrapper.find('[data-testid="integration-secret"]').element as HTMLInputElement).value).toBe('obk_synthetic-secret')
    expect(wrapper.text()).toContain('onlineBooking.integration.active')

    await clickByText(wrapper, 'onlineBooking.integration.revoke')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.integration.inactive'))
    expect(window.confirm).toHaveBeenCalledWith('onlineBooking.integration.revokeConfirm')
    expect(del).toHaveBeenCalledWith(`${INTEGRATION}/secret`)
    expect(wrapper.find('[data-testid="integration-secret"]').exists()).toBe(false)
  })
})
