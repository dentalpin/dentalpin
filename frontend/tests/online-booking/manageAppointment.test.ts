import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { VueWrapper } from '@vue/test-utils'
import en from '#module-layers/online_booking/frontend/i18n/locales/en.json'
import es from '#module-layers/online_booking/frontend/i18n/locales/es.json'
import ManagePage from '#module-layers/online_booking/frontend/pages/p/booking/manage/[clinicId].vue'
import { PublicBookingError } from '#module-layers/online_booking/frontend/utils/publicBookingError'
import { takeManageFragment } from '#module-layers/online_booking/frontend/utils/publicBooking'

vi.mock('#module-layers/online_booking/frontend/composables/usePublicBooking', async importOriginal => ({
  ...(await importOriginal<typeof import('#module-layers/online_booking/frontend/composables/usePublicBooking')>()),
  usePublicBooking: () => api
}))

const CLINIC = '0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d'
const TOKEN = 'synthetic.signed.token-value-0123456789'

const api = vi.hoisted(() => ({
  config: vi.fn(),
  availability: vi.fn(),
  manageMeta: vi.fn(),
  manageCancel: vi.fn(),
  manageChange: vi.fn()
}))
const loadLocaleMessages = vi.hoisted(() => vi.fn(async () => {}))

mockNuxtImport('useRoute', () => () => ({ params: { clinicId: CLINIC }, meta: {} }))
mockNuxtImport('useI18n', () => () => ({
  locale: ref('en'),
  locales: ref([{ code: 'en', name: 'English' }, { code: 'es', name: 'Español' }]),
  loadLocaleMessages,
  t: (key: string, values: Record<string, string> = {}) => {
    const text = key.split('.').reduce<unknown>((node, part) => (node as Record<string, unknown>)?.[part], en)
    if (typeof text !== 'string') throw new Error(`missing i18n key ${key}`)
    return text.replace(/\{(\w+)\}/g, (_, name) => values[name] ?? '')
  }
}))

function meta(overrides: Record<string, unknown> = {}) {
  return {
    clinic_name: 'Synthetic Clinic',
    clinic_phone: '+34 600 000 000',
    start_time: '2027-03-08T09:30:00Z',
    end_time: '2027-03-08T10:00:00Z',
    timezone: 'UTC',
    status: 'open',
    can_cancel: true,
    can_change: true,
    reason: 'first_visit',
    slot_minutes: 30,
    ...overrides
  }
}

function open(intent: 'cancel' | 'change' = 'cancel') {
  window.history.replaceState(null, '', `/p/booking/manage/${CLINIC}#t=${TOKEN}&i=${intent}`)
  return mountSuspended(ManagePage)
}

describe('manage appointment page', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    for (const fn of Object.values(api)) fn.mockReset()
    api.config.mockResolvedValue({ clinic_name: 'Synthetic Clinic', branding: { logo_url: null, accent_color: '#127f83' } })
    api.manageMeta.mockResolvedValue(meta())
    api.availability.mockResolvedValue({ days: [{ date: '2027-03-09', starts: ['2027-03-09T09:00:00Z', '2027-03-09T15:00:00Z'] }] })
  })
  afterEach(() => {
    wrapper?.unmount()
    window.history.replaceState(null, '', '/')
  })

  it('has the same keys in every locale as English', async () => {
    const keys = Object.keys(en.onlineBooking.manage)
    expect(Object.keys(es.onlineBooking.manage)).toEqual(keys)
  })

  it('reads the token from the fragment and removes it from the address bar', () => {
    window.history.replaceState(null, '', `/p/booking/manage/${CLINIC}#t=abc&i=change`)
    expect(takeManageFragment()).toEqual({ token: 'abc', intent: 'change' })
    expect(window.location.hash).toBe('')
    expect(takeManageFragment()).toBeNull()
  })

  it('opening the link only reads: nothing is cancelled until the button is pressed', async () => {
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-cancel"]').exists()).toBe(true))
    expect(api.manageMeta).toHaveBeenCalledWith(TOKEN)
    expect(api.manageCancel).not.toHaveBeenCalled()
    expect(window.location.hash).toBe('')
    // Only the date, time and clinic are shown.
    expect(wrapper.text()).toContain('Synthetic Clinic')
    expect(wrapper.text()).toContain('March 8, 2027')
  })

  it('cancels once, with the token in the body', async () => {
    api.manageCancel.mockResolvedValue({ status: 'cancelled' })
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-cancel"]').exists()).toBe(true))
    await wrapper.find('[data-testid="manage-cancel"]').trigger('click')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Your appointment has been cancelled.'))
    expect(api.manageCancel).toHaveBeenCalledTimes(1)
    expect(api.manageCancel).toHaveBeenCalledWith(TOKEN)
  })

  it('change: offers free times, keeps the current appointment and sends the chosen slot', async () => {
    api.manageChange.mockResolvedValue({ status: 'requested', start_time: '2027-03-09T09:00:00Z' })
    wrapper = await open('change')
    await vi.waitFor(() => expect(wrapper!.findAll('[data-testid="manage-slot"]').length).toBe(2))
    expect(api.availability.mock.calls[0]![2]).toBe('first_visit')
    expect(wrapper.text()).toContain('stays as it is until the clinic confirms')
    await wrapper.findAll('[data-testid="manage-slot"]')[0]!.trigger('click')
    await wrapper.find('[data-testid="manage-change"]').trigger('click')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Request received'))
    expect(api.manageChange).toHaveBeenCalledWith(TOKEN, '2027-03-09T09:00:00Z', 'en')
    expect(api.manageCancel).not.toHaveBeenCalled()
  })

  it('late appointments show the phone number and no actions', async () => {
    api.manageMeta.mockResolvedValue(meta({ status: 'late', can_cancel: false, can_change: false, reason: null }))
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('too close'))
    expect(wrapper.find('[data-testid="manage-cancel"]').exists()).toBe(false)
    expect(wrapper.find('a[href^="tel:"]').exists()).toBe(true)
  })

  it('another professional: cancel works, change falls back to the phone', async () => {
    api.manageMeta.mockResolvedValue(meta({ can_change: false, reason: null }))
    wrapper = await open('change')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-cancel"]').exists()).toBe(true))
    expect(wrapper.text()).toContain('please call the clinic')
    expect(api.availability).not.toHaveBeenCalled()
  })

  it('an invalid, expired or stale link shows one generic message', async () => {
    api.manageMeta.mockRejectedValue(new PublicBookingError(410))
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('This link is no longer valid'))
    expect(wrapper.find('[data-testid="manage-cancel"]').exists()).toBe(false)
  })

  it('a taken slot reloads the times and says so', async () => {
    api.manageChange.mockRejectedValue(new PublicBookingError(409))
    wrapper = await open('change')
    await vi.waitFor(() => expect(wrapper!.findAll('[data-testid="manage-slot"]').length).toBe(2))
    await wrapper.findAll('[data-testid="manage-slot"]')[0]!.trigger('click')
    await wrapper.find('[data-testid="manage-change"]').trigger('click')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('no longer available'))
    expect(api.availability).toHaveBeenCalledTimes(2)
  })

  it('shows the clinic name beside the logo with empty alt when logo_includes_name is off', async () => {
    api.config.mockResolvedValue({
      clinic_name: 'Synthetic Clinic',
      branding: {
        logo_url: `/api/v1/online_booking/public/${CLINIC}/logo`,
        logo_includes_name: false,
        accent_color: '#127f83'
      }
    })
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-logo"]').exists()).toBe(true))
    expect(wrapper.find('[data-testid="manage-logo"]').attributes('alt')).toBe('')
    expect(wrapper.find('[data-testid="manage-clinic-name"]').text()).toBe('Synthetic Clinic')
  })

  it('hides the clinic name and puts it in alt when logo_includes_name is on with a logo', async () => {
    api.config.mockResolvedValue({
      clinic_name: 'Synthetic Clinic',
      branding: {
        logo_url: `/api/v1/online_booking/public/${CLINIC}/logo`,
        logo_includes_name: true,
        accent_color: '#127f83'
      }
    })
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-logo"]').exists()).toBe(true))
    expect(wrapper.find('[data-testid="manage-logo"]').attributes('alt')).toBe('Synthetic Clinic')
    expect(wrapper.find('[data-testid="manage-clinic-name"]').exists()).toBe(false)
  })

  it('keeps the clinic name visible without a logo even if logo_includes_name is true', async () => {
    api.config.mockResolvedValue({
      clinic_name: 'Synthetic Clinic',
      branding: {
        logo_url: null,
        logo_includes_name: true,
        accent_color: '#127f83'
      }
    })
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-cancel"]').exists()).toBe(true))
    expect(wrapper.find('[data-testid="manage-logo"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="manage-clinic-name"]').text()).toBe('Synthetic Clinic')
  })

  it('falls back to showing the clinic name if the logo image fails to load', async () => {
    api.config.mockResolvedValue({
      clinic_name: 'Synthetic Clinic',
      branding: {
        logo_url: `/api/v1/online_booking/public/${CLINIC}/logo`,
        logo_includes_name: true,
        accent_color: '#127f83'
      }
    })
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-logo"]').exists()).toBe(true))
    expect(wrapper.find('[data-testid="manage-clinic-name"]').exists()).toBe(false)
    await wrapper.find('[data-testid="manage-logo"]').trigger('error')
    expect(wrapper.find('[data-testid="manage-logo"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="manage-clinic-name"]').text()).toBe('Synthetic Clinic')
  })
})
