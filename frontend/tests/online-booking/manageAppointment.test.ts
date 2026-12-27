import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { VueWrapper } from '@vue/test-utils'
import en from '#module-layers/online_booking/frontend/i18n/locales/en.json'
import es from '#module-layers/online_booking/frontend/i18n/locales/es.json'
import ar from '#module-layers/online_booking/frontend/i18n/locales/ar.json'
import de from '#module-layers/online_booking/frontend/i18n/locales/de.json'
import fr from '#module-layers/online_booking/frontend/i18n/locales/fr.json'
import hi from '#module-layers/online_booking/frontend/i18n/locales/hi.json'
import hu from '#module-layers/online_booking/frontend/i18n/locales/hu.json'
import itLocale from '#module-layers/online_booking/frontend/i18n/locales/it.json'
import pl from '#module-layers/online_booking/frontend/i18n/locales/pl.json'
import pt from '#module-layers/online_booking/frontend/i18n/locales/pt.json'
import ta from '#module-layers/online_booking/frontend/i18n/locales/ta.json'
import te from '#module-layers/online_booking/frontend/i18n/locales/te.json'
import ManagePage from '#module-layers/online_booking/frontend/pages/p/booking/manage/[clinicId].vue'
import { PublicBookingError } from '#module-layers/online_booking/frontend/utils/publicBookingError'
import { takeManageFragment } from '#module-layers/online_booking/frontend/utils/publicBooking'
import * as appointmentCalendar from '#module-layers/online_booking/frontend/utils/appointmentCalendar'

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
    clinic_address: 'Synthetic Clinic, Calle Sintética 10, Madrid, 28001',
    start_time: '2027-03-08T09:30:00Z',
    end_time: '2027-03-08T10:00:00Z',
    timezone: 'UTC',
    status: 'open',
    can_cancel: true,
    can_change: true,
    reason: 'first_visit',
    slot_minutes: 30,
    calendar_enabled: false,
    calendar_uid: null,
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
    const allLocales = { es, ar, de, fr, hi, hu, it: itLocale, pl, pt, ta, te }
    for (const [code, messages] of Object.entries(allLocales)) {
      expect(Object.keys(messages.onlineBooking.manage), `locale ${code}`).toEqual(keys)
      expect(messages.onlineBooking.manage.calendarTitle, `${code}.calendarTitle`).not.toBe(en.onlineBooking.manage.calendarTitle)
      expect(messages.onlineBooking.manage.calendarIcs, `${code}.calendarIcs`).not.toBe(en.onlineBooking.manage.calendarIcs)
      expect(messages.onlineBooking.manage.calendarNote, `${code}.calendarNote`).not.toBe(en.onlineBooking.manage.calendarNote)
      expect(messages.onlineBooking.manage.calendarEventLabel, `${code}.calendarEventLabel`).not.toBe(en.onlineBooking.manage.calendarEventLabel)
    }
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

  it('hides the add-to-calendar block when the clinic calendar setting is off', async () => {
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-cancel"]').exists()).toBe(true))
    expect(wrapper.find('[data-testid="manage-calendar"]').exists()).toBe(false)
  })

  it('shows Google Calendar and .ics download when enabled on an open appointment', async () => {
    const uid = '11111111-2222-3333-4444-555555555555@dentalpin.com'
    api.manageMeta.mockResolvedValue(meta({ calendar_enabled: true, calendar_uid: uid }))
    const downloadSpy = vi.spyOn(appointmentCalendar, 'downloadAppointmentIcs').mockImplementation(() => {})

    try {
      wrapper = await open('cancel')
      await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-calendar"]').exists()).toBe(true))

      const googleLink = wrapper.find('[data-testid="manage-calendar-google"]')
      expect(googleLink.exists()).toBe(true)
      expect(googleLink.attributes('target')).toBe('_blank')
      expect(googleLink.attributes('rel')).toBe('noopener noreferrer')
      const href = googleLink.attributes('href') || ''
      const parsed = new URL(href)
      expect(parsed.origin).toBe('https://calendar.google.com')
      expect(parsed.searchParams.get('text')).toBe('Appointment · Synthetic Clinic')
      expect(parsed.searchParams.get('dates')).toBe('20270308T093000Z/20270308T100000Z')
      expect(parsed.searchParams.get('location')).toBe('Synthetic Clinic, Calle Sintética 10, Madrid, 28001')
      expect(parsed.searchParams.get('details')).toBe('Synthetic Clinic, Calle Sintética 10, Madrid, 28001\n+34 600 000 000')

      await wrapper.find('[data-testid="manage-calendar-ics"]').trigger('click')
      expect(downloadSpy).toHaveBeenCalledTimes(1)
      const ics = downloadSpy.mock.calls[0]![0]
      expect(ics).toContain(`UID:${uid}\r\n`)
      expect(ics).toContain('DTSTART:20270308T093000Z\r\n')
      expect(ics).toContain('DTEND:20270308T100000Z\r\n')
      expect(ics).toContain('SUMMARY:Appointment · Synthetic Clinic\r\n')
      expect(ics).not.toContain('first_visit')
    } finally {
      downloadSpy.mockRestore()
    }
  })

  it('keeps the add-to-calendar block visible when the appointment is late', async () => {
    api.manageMeta.mockResolvedValue(meta({
      status: 'late',
      can_cancel: false,
      can_change: false,
      reason: null,
      calendar_enabled: true,
      calendar_uid: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee@dentalpin.com'
    }))
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('too close'))
    expect(wrapper.find('[data-testid="manage-calendar"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="manage-calendar-google"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="manage-calendar-ics"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="manage-cancel"]').exists()).toBe(false)
  })

  it('hides the add-to-calendar block on invalid links and after cancelling', async () => {
    api.manageMeta.mockRejectedValue(new PublicBookingError(410))
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('This link is no longer valid'))
    expect(wrapper.find('[data-testid="manage-calendar"]').exists()).toBe(false)
    wrapper.unmount()

    api.manageMeta.mockResolvedValue(meta({
      calendar_enabled: true,
      calendar_uid: 'bbbbbbbb-bbbb-cccc-dddd-eeeeeeeeeeee@dentalpin.com'
    }))
    api.manageCancel.mockResolvedValue({ status: 'cancelled' })
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-calendar"]').exists()).toBe(true))
    await wrapper.find('[data-testid="manage-cancel"]').trigger('click')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Your appointment has been cancelled.'))
    expect(wrapper.find('[data-testid="manage-calendar"]').exists()).toBe(false)
  })
})
