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

const calendar = {
  content: 'BEGIN:VCALENDAR\r\nSUMMARY:Clínica\r\n continuación\r\nSEQUENCE:86659200\r\nEND:VCALENDAR\r\n',
  google_url: 'https://calendar.google.com/calendar/render?action=TEMPLATE&text=Cl%C3%ADnica'
}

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
    calendar: null,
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
    expect(api.manageMeta).toHaveBeenCalledWith(TOKEN, 'en')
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

  it('uses the server URL and downloads the unchanged calendar as appointment.ics', async () => {
    api.manageMeta.mockResolvedValue(meta({ calendar }))
    const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:synthetic')
    const revokeUrl = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})

    try {
      wrapper = await open('cancel')
      await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-calendar"]').exists()).toBe(true))

      const googleLink = wrapper.find('[data-testid="manage-calendar-google"]')
      expect(googleLink.attributes('target')).toBe('_blank')
      expect(googleLink.attributes('rel')).toBe('noopener noreferrer')
      expect(googleLink.attributes('href')).toBe(calendar.google_url)

      await wrapper.find('[data-testid="manage-calendar-ics"]').trigger('click')
      const blob = createUrl.mock.calls[0]![0] as Blob
      expect(blob.type).toBe('text/calendar;charset=utf-8')
      expect(await blob.text()).toBe(calendar.content)
      const link = click.mock.contexts[0] as HTMLAnchorElement
      expect(link.download).toBe('appointment.ics')
      expect(link.href).toBe('blob:synthetic')
      await vi.waitFor(() => expect(revokeUrl).toHaveBeenCalledWith('blob:synthetic'))
    } finally {
      createUrl.mockRestore()
      revokeUrl.mockRestore()
      click.mockRestore()
    }
  })

  it('refreshes the calendar in the selected language and ignores stale replies', async () => {
    const spanish = { content: 'SUMMARY:Cita', google_url: 'https://calendar.google.com/?text=Cita' }
    let resolveSpanish!: (value: ReturnType<typeof meta>) => void
    api.manageMeta.mockResolvedValueOnce(meta({ calendar }))
      .mockImplementationOnce(() => new Promise((resolve) => {
        resolveSpanish = resolve
      }))
      .mockResolvedValueOnce(meta({ calendar }))
      .mockResolvedValueOnce(meta({ calendar: spanish }))
    wrapper = await open()
    const language = wrapper.find('select')
    const google = () => wrapper!.find('[data-testid="manage-calendar-google"]')
    await vi.waitFor(() => expect(google().attributes('href')).toBe(calendar.google_url))
    await language.setValue('es')
    await vi.waitFor(() => expect(api.manageMeta).toHaveBeenLastCalledWith(TOKEN, 'es'))
    expect(google().exists()).toBe(false)
    await language.setValue('en')
    await vi.waitFor(() => expect(google().exists()).toBe(true))
    resolveSpanish(meta({ calendar: spanish }))
    await nextTick()
    expect(google().attributes('href')).toBe(calendar.google_url)
    await language.setValue('es')
    await vi.waitFor(() => expect(google().attributes('href')).toBe(spanish.google_url))
  })

  it('keeps the add-to-calendar block visible when the appointment is late', async () => {
    api.manageMeta.mockResolvedValue(meta({
      status: 'late',
      can_cancel: false,
      can_change: false,
      reason: null,
      calendar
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

    api.manageMeta.mockResolvedValue(meta({ calendar }))
    api.manageCancel.mockResolvedValue({ status: 'cancelled' })
    wrapper = await open('cancel')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-calendar"]').exists()).toBe(true))
    await wrapper.find('[data-testid="manage-cancel"]').trigger('click')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Your appointment has been cancelled.'))
    expect(wrapper.find('[data-testid="manage-calendar"]').exists()).toBe(false)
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
