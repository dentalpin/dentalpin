import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { VueWrapper } from '@vue/test-utils'
import RequestsPage from '#module-layers/online_booking/frontend/pages/online-booking/index.vue'

const { get, post, put, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, post, put, patch }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useClinic', () => () => ({ currentClinic: ref({ timezone: 'Europe/Madrid' }) }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))

const row = {
  id: 'request-1', status: 'confirmed', start_time: '2030-01-07T09:00:00Z',
  end_time: '2030-01-07T09:30:00Z', default_duration_minutes: 45, contact_name: 'Synthetic Person',
  contact_email: 'synthetic@example.com', contact_phone: '+34 600 000 000', reason: 'checkup'
}

function clickByText(wrapper: VueWrapper, text: string) {
  const button = wrapper.findAll('button').find(element => element.text().includes(text))
  expect(button, `missing button ${text}`).toBeDefined()
  return button!.trigger('click')
}

describe('online booking reception', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    post.mockReset()
    put.mockReset()
    patch.mockReset()
    put.mockResolvedValue({ data: {} })
    patch.mockResolvedValue({ data: { module: 'online_booking', settings: [], values: { logo_includes_name: false } } })
    get.mockImplementation(async (url: string) => {
      if (url === '/api/v1/online_booking/settings') return { data: { enabled: false, require_email_confirmation: true, confirmation_minutes: 30, slot_minutes: 30, window_days: 30, min_notice_minutes: 60, public_url: null, professional_id: null, reasons: [{ id: 'first_visit', name_es: 'Primera visita', name_en: 'First visit', duration_minutes: 30, active: true }], accent_color: null, title_es: 'Cita', intro_es: null, title_en: null, intro_en: null } }
      if (url.includes('/patient-suggestions') || url.startsWith('/api/v1/patients')) return { data: [{ id: 'patient-1', first_name: 'Synthetic', last_name: 'Patient', email: 'synthetic@example.com' }] }
      if (url === '/api/v1/settings/online_booking') return { data: { values: Object.fromEntries(['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'].map(day => [`latest_start_${day}_minutes`, null])) } }
      if (url.includes('/free-slots?')) return { data: { slots: [] } }
      if (url === '/api/v1/auth/professionals') return { data: [{ id: 'professional-1', first_name: 'Test', last_name: 'Dentist' }] }
      if (url === '/api/v1/agenda/cabinets') return { data: [{ id: 'cabinet-1', name: 'Room' }] }
      return { data: [row] }
    })
    post.mockResolvedValue({ data: {} })
  })
  afterEach(() => wrapper?.unmount())

  it('shows the primary action as enabled for a confirmed request', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Synthetic Person'))
    const button = wrapper.findAll('button').find(element => element.text() === 'onlineBooking.accept')
    expect(button).toBeDefined()
    expect(button!.attributes('disabled')).toBeUndefined()
    expect(button!.classes()).toContain('bg-primary')
  })

  it('requires a selected patient before accepting and reports conflicts', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Synthetic Person'))
    await clickByText(wrapper, 'onlineBooking.accept')
    await clickByText(wrapper, 'onlineBooking.confirmAccept')
    expect(post).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('onlineBooking.selectPatient')
    await wrapper.find('#patient-search').setValue('Synthetic')
    await wrapper.find('form').trigger('submit')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Synthetic Patient'))
    await clickByText(wrapper, 'Synthetic Patient')
    ;(wrapper.vm as unknown as { professionalId: string }).professionalId = 'professional-1'
    post.mockRejectedValueOnce({ statusCode: 409 })
    await clickByText(wrapper, 'onlineBooking.confirmAccept')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.conflict'))
    expect(post).toHaveBeenCalledWith('/api/v1/online_booking/requests/request-1/accept', { patient_id: 'patient-1', professional_id: 'professional-1', cabinet_id: null, duration_minutes: 45 }, { errorToast: false })
  })

  it('prefills the requested slot and sends another agreed time as an offset-aware instant', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Synthetic Person'))
    await clickByText(wrapper, 'onlineBooking.accept')
    // 09:00Z on 2030-01-07 is 10:00 in Madrid.
    expect((wrapper.find('input[type=date]').element as HTMLInputElement).value).toBe('2030-01-07')
    expect((wrapper.find('input[type=time]').element as HTMLInputElement).value).toBe('10:00')
    expect(wrapper.text()).not.toContain('onlineBooking.requestedSlot')
    await wrapper.find('#patient-search').setValue('Synthetic')
    await wrapper.find('form').trigger('submit')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Synthetic Patient'))
    await clickByText(wrapper, 'Synthetic Patient')
    ;(wrapper.vm as unknown as { professionalId: string }).professionalId = 'professional-1'
    await wrapper.find('input[type=date]').setValue('2030-01-08')
    await wrapper.find('input[type=time]').setValue('16:30')
    expect(wrapper.text()).toContain('onlineBooking.requestedSlot')
    await clickByText(wrapper, 'onlineBooking.confirmAccept')
    expect(post).toHaveBeenCalledWith('/api/v1/online_booking/requests/request-1/accept', { patient_id: 'patient-1', professional_id: 'professional-1', cabinet_id: null, duration_minutes: 45, start_time: '2030-01-08T15:30:00.000Z' }, { errorToast: false })
  })

  it('creates a new patient only after explicit entry and confirmation', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Synthetic Person'))
    await clickByText(wrapper, 'onlineBooking.accept')
    await wrapper.find('input[value="new"]').setValue()
    const fields = wrapper.findAll('input[maxlength="100"]')
    expect(fields).toHaveLength(2)
    expect((fields[0]!.element as HTMLInputElement).value).toBe('Synthetic')
    expect((fields[1]!.element as HTMLInputElement).value).toBe('Person')
    expect((wrapper.find('input[type=email]').element as HTMLInputElement).value).toBe('synthetic@example.com')
    expect((wrapper.find('input[type=tel]').element as HTMLInputElement).value).toBe('+34 600 000 000')
    ;(wrapper.vm as unknown as { professionalId: string }).professionalId = 'professional-1'
    await clickByText(wrapper, 'onlineBooking.confirmAccept')
    expect(post).toHaveBeenCalledWith('/api/v1/online_booking/requests/request-1/accept', { first_name: 'Synthetic', last_name: 'Person', email: 'synthetic@example.com', phone: '+34 600 000 000', professional_id: 'professional-1', cabinet_id: null, duration_minutes: 45 }, { errorToast: false })
  })

  it('suggests contact matches and splits a long name on its last space, editable', async () => {
    get.mockImplementation(async (url: string) => {
      if (url.includes('/patient-suggestions')) return { data: [{ id: 'match', first_name: 'Match', last_name: 'Patient', match_reason: 'name' }, { id: 'email', first_name: 'Email', last_name: 'Patient', match_reason: 'email' }, { id: 'phone', first_name: 'Phone', last_name: 'Patient', match_reason: 'phone' }] }
      if (url === '/api/v1/settings/online_booking') return { data: { values: Object.fromEntries(['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'].map(day => [`latest_start_${day}_minutes`, null])) } }
      if (url.includes('/free-slots?')) return { data: { slots: [] } }
      if (url === '/api/v1/auth/professionals') return { data: [{ id: 'professional-1', first_name: 'Test', last_name: 'Dentist' }] }
      if (url === '/api/v1/agenda/cabinets') return { data: [] }
      return { data: [{ ...row, contact_name: 'María de la Prueba' }] }
    })
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('María de la Prueba'))
    await clickByText(wrapper, 'onlineBooking.accept')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Match Patient'))
    expect((wrapper.find('#patient-search').element as HTMLInputElement).value).toBe('María de la Prueba')
    for (const reason of ['name', 'email', 'phone']) expect(wrapper.text()).toContain(`onlineBooking.matchReason.${reason}`)
    await wrapper.find('input[value="new"]').setValue()
    const fields = wrapper.findAll('input[maxlength="100"]')
    expect((fields[0]!.element as HTMLInputElement).value).toBe('María de la')
    expect((fields[1]!.element as HTMLInputElement).value).toBe('Prueba')
    await fields[1]!.setValue('Otra')
    expect((fields[1]!.element as HTMLInputElement).value).toBe('Otra')
  })

  async function openNewPatientForm(requestRow: Record<string, unknown>) {
    get.mockImplementation(async (url: string) => {
      if (url.includes('/patient-suggestions')) return { data: [] }
      if (url === '/api/v1/settings/online_booking') return { data: { values: Object.fromEntries(['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'].map(day => [`latest_start_${day}_minutes`, null])) } }
      if (url.includes('/free-slots?')) return { data: { slots: [] } }
      if (url === '/api/v1/auth/professionals') return { data: [{ id: 'professional-1', first_name: 'Test', last_name: 'Dentist' }, { id: 'professional-2', first_name: 'Other', last_name: 'Dentist' }] }
      if (url === '/api/v1/agenda/cabinets') return { data: [] }
      return { data: [requestRow] }
    })
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain(String(requestRow.contact_name)))
    await clickByText(wrapper, 'onlineBooking.accept')
    await vi.waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/agenda/cabinets'))
    await wrapper.find('input[value="new"]').setValue()
    return wrapper.findAll('input[maxlength="100"]').map(field => (field.element as HTMLInputElement).value)
  }

  it('keeps a single-word contact name in the first name only', async () => {
    expect(await openNewPatientForm({ ...row, contact_name: 'Synthetic' })).toEqual(['Synthetic', ''])
  })

  it('prefers the separately captured first and last name over splitting', async () => {
    const values = await openNewPatientForm({ ...row, contact_name: 'Ana Maria Lopez Ruiz', contact_first_name: 'Ana Maria', contact_last_name: 'Lopez Ruiz' })
    expect(values).toEqual(['Ana Maria', 'Lopez Ruiz'])
  })

  it('preselects the professional configured on the request', async () => {
    await openNewPatientForm({ ...row, professional_id: 'professional-2' })
    await vi.waitFor(() => expect((wrapper!.vm as unknown as { professionalId: string }).professionalId).toBe('professional-2'))
    await clickByText(wrapper!, 'onlineBooking.confirmAccept')
    expect(post).toHaveBeenCalledWith('/api/v1/online_booking/requests/request-1/accept', expect.objectContaining({ professional_id: 'professional-2' }), { errorToast: false })
  })

  it('leaves the professional empty when the request professional is no longer listed', async () => {
    await openNewPatientForm({ ...row, professional_id: 'professional-gone' })
    expect((wrapper!.vm as unknown as { professionalId: string }).professionalId).toBe('')
    await clickByText(wrapper!, 'onlineBooking.confirmAccept')
    expect(post).not.toHaveBeenCalled()
  })

  it('hides the limits and still saves the rest when registry settings fail to load', async () => {
    const original = get.getMockImplementation()!
    get.mockImplementation(async (url: string) => {
      if (url === '/api/v1/settings/online_booking') throw new Error('unavailable')
      return original(url)
    })
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.rules'))
    expect(wrapper.find('#latest-start-monday').exists()).toBe(false)
    await clickByText(wrapper, 'onlineBooking.saveSettings')
    await vi.waitFor(() => expect(put).toHaveBeenCalled())
    expect(patch).not.toHaveBeenCalled()
  })

  it('preserves off-grid values and sends only changed limits', async () => {
    const original = get.getMockImplementation()!
    get.mockImplementation(async (url: string) => {
      const result = await original(url)
      if (url === '/api/v1/settings/online_booking') result.data.values.latest_start_monday_minutes = 1111
      return result
    })
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.find('#latest-start-monday').exists()).toBe(true))
    expect(wrapper.find('#latest-start-monday').text()).toContain('18:31')
    await clickByText(wrapper, 'onlineBooking.saveSettings')
    await vi.waitFor(() => expect(put).toHaveBeenCalled())
    expect(patch).not.toHaveBeenCalled()
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.find('#latest-start-monday').exists()).toBe(true))
    await wrapper.find('#latest-start-monday').setValue('1110')
    await clickByText(wrapper, 'onlineBooking.saveSettings')
    await vi.waitFor(() => expect(patch).toHaveBeenCalledWith('/api/v1/settings/online_booking', { values: { latest_start_monday_minutes: 1110 } }, { errorToast: false }))
  })

  it('shows booking limits, optional questions and the logo chooser', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.rules'))
    expect(wrapper.text()).toContain('onlineBooking.perPatient')
    expect(wrapper.text()).toContain('onlineBooking.bufferBefore')
    expect(wrapper.text()).toContain('onlineBooking.askExisting')
    expect(wrapper.text()).toContain('onlineBooking.allowComment')
    expect(wrapper.find('input[type=color]').exists()).toBe(true)
    expect(wrapper.find('input[type=file]').exists()).toBe(true)
    const save = wrapper.findAll('button').find(button => button.text().includes('onlineBooking.saveSettings'))
    expect(save?.classes()).toContain('bg-primary')
  })

  it('labels the color selector separately from the hexadecimal input', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.find('input[type="color"]').exists()).toBe(true))
    expect(wrapper.find('input[type="color"]').attributes('aria-label')).toBe('onlineBooking.colorPicker')
    expect(wrapper.find('input[placeholder="#127f83"]').attributes('aria-label')).toBe('onlineBooking.accentColor')
  })

  it('labels the logo field differently from its upload button (#1226)', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.rules'))
    const label = wrapper.findAll('label').find(element => element.text() === 'onlineBooking.logo')
    expect(label, 'missing logo field label').toBeDefined()
    const button = wrapper.findAll('button').find(element => element.text() === 'onlineBooking.logoUpload')
    expect(button, 'missing logo upload button').toBeDefined()
    expect(label!.text()).not.toBe(button!.text())
  })

  it.each([
    [['body', 'reasons', 2, 'duration_minutes'], 'Input should be less than or equal to 480', 'onlineBooking.reasonDuration (3)'],
    [['body', 'embed_origins'], 'Expected HTTPS origin', 'onlineBooking.embedOrigins']
  ])('shows a field-specific 422 error', async (loc, message, field) => {
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.rules'))
    put.mockRejectedValueOnce({ statusCode: 422, data: { detail: [{ loc, msg: message }] } })
    await clickByText(wrapper, 'onlineBooking.saveSettings')
    await vi.waitFor(() => expect(wrapper!.find('[role="alert"]').text()).toContain(field))
    expect(wrapper!.find('[role="alert"]').text()).toContain(message)
    expect(put).toHaveBeenCalledWith('/api/v1/online_booking/settings', expect.anything(), { errorToast: false })
  })

  it.each(['Invalid professional', 'Existing reasons must be retained; deactivate them instead'])(
    'shows the service validation message: %s', async (message) => {
      wrapper = await mountSuspended(RequestsPage)
      await clickByText(wrapper, 'onlineBooking.settingsTitle')
      await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.rules'))
      put.mockRejectedValueOnce({ statusCode: 422, data: { message } })
      await clickByText(wrapper, 'onlineBooking.saveSettings')
      await vi.waitFor(() => expect(wrapper!.find('[role="alert"]').text()).toContain(message))
      expect(wrapper!.find('[role="alert"]').text()).not.toContain('onlineBooking.settingsError')
    }
  )

  it('strips the Pydantic prefix and labels fields without exposing raw keys', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.rules'))
    put.mockRejectedValueOnce({ statusCode: 422, data: { detail: [
      { loc: ['body', 'title_es'], msg: 'Value error, Invalid title' },
      { loc: ['body', 'slot_minutes'], msg: 'Invalid interval' },
      { loc: ['body', 'reasons'], msg: 'Invalid reasons' },
      { loc: ['body', 'reasons', 0, 'buffer_before'], msg: 'Invalid buffer' },
      { loc: ['body', 'daily_limit'], msg: 'Invalid limit' }
    ] } })
    await clickByText(wrapper, 'onlineBooking.saveSettings')
    await vi.waitFor(() => expect(wrapper!.find('[role="alert"]').text()).toContain('onlineBooking.titleEs: Invalid title'))
    const alert = wrapper!.find('[role="alert"]').text()
    expect(alert).toContain('onlineBooking.slotInterval: Invalid interval')
    expect(alert).toContain('onlineBooking.visitReasons: Invalid reasons')
    expect(alert).toContain('onlineBooking.bufferBefore (1): Invalid buffer')
    expect(alert).toContain('onlineBooking.perDay: Invalid limit')
    expect(alert).not.toContain('Value error, ')
  })

  it('adds, removes and deduplicates staff recipients', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.addEmail'))
    for (const address of ['one@example.org', 'two@example.org', 'TWO@example.org']) {
      await clickByText(wrapper, 'onlineBooking.addEmail')
      await wrapper.findAll('input[type="email"]').at(-1)!.setValue(address)
    }
    await wrapper.get('button[aria-label="onlineBooking.removeEmail 1"]').trigger('click')
    await clickByText(wrapper, 'onlineBooking.saveSettings')
    await vi.waitFor(() => expect(put).toHaveBeenCalledWith('/api/v1/online_booking/settings',
      expect.objectContaining({ staff_emails: ['two@example.org'] }), { errorToast: false }))
  })

  it('keeps the confirmation window when turning email confirmation off', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    const minutes = '[data-testid="booking-confirmation-minutes"]'
    await vi.waitFor(() => expect(wrapper!.find(minutes).exists()).toBe(true))
    await wrapper.find(minutes).setValue('120')
    await wrapper.find('[data-testid="booking-require-email"]').setValue(false)
    expect(wrapper.find(minutes).exists()).toBe(false)
    await clickByText(wrapper, 'onlineBooking.saveSettings')
    await vi.waitFor(() => expect(put).toHaveBeenCalledWith('/api/v1/online_booking/settings',
      expect.objectContaining({ require_email_confirmation: false, confirmation_minutes: 120 }), { errorToast: false }))
  })

  it('saves public branding without losing other settings', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.find('input[maxlength="120"]').exists()).toBe(true))
    await wrapper.find('input[maxlength="120"]').setValue('Reserva dental')
    await clickByText(wrapper, 'onlineBooking.saveSettings')
    await vi.waitFor(() => expect(put).toHaveBeenCalledWith('/api/v1/online_booking/settings', expect.objectContaining({ enabled: false, slot_minutes: 30, title_es: 'Reserva dental' }), { errorToast: false }))
  })

  it('allows adding a visit reason and saving its duration', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.visitReasons'))
    await clickByText(wrapper, 'onlineBooking.addReason')
    const names = wrapper.findAll('input[maxlength="80"]')
    await names[2]!.setValue('Tratamiento')
    await names[3]!.setValue('Treatment')
    const durations = wrapper.findAll('input[type="number"]')
    expect(durations[durations.length - 5]!.attributes('max')).toBe('480')
    await durations[durations.length - 5]!.setValue('75')
    await clickByText(wrapper, 'onlineBooking.saveSettings')
    await vi.waitFor(() => expect(put).toHaveBeenCalledWith('/api/v1/online_booking/settings', expect.objectContaining({ reasons: expect.arrayContaining([expect.objectContaining({ name_es: 'Tratamiento', name_en: 'Treatment', duration_minutes: 75, active: true })]) }), { errorToast: false }))
  })

  it('paginates the queue and announces successful rejection', async () => {
    get.mockResolvedValueOnce({ data: [row], total: 51, page: 1, page_size: 50 })
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Synthetic Person'))
    await clickByText(wrapper, 'onlineBooking.next')
    await vi.waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/online_booking/requests', { errorToast: false, query: { page: 2 } }))
    await clickByText(wrapper, 'onlineBooking.reject')
    await wrapper.find('textarea').setValue('Please call us')
    await clickByText(wrapper, 'onlineBooking.confirmReject')
    await vi.waitFor(() => expect(wrapper!.find('[role="status"]').text()).toContain('onlineBooking.rejected'))
  })

  it('requires a rejection message before sending', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Synthetic Person'))
    await clickByText(wrapper, 'onlineBooking.reject')
    await clickByText(wrapper, 'onlineBooking.confirmReject')
    expect(post).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('onlineBooking.messageRequired')
    await wrapper.find('textarea').setValue('Please call us')
    await clickByText(wrapper, 'onlineBooking.confirmReject')
    expect(post).toHaveBeenCalledWith('/api/v1/online_booking/requests/request-1/reject', { message: 'Please call us' }, { errorToast: false })
  })

  it('requires a surname before creating a patient from a one-word name (#1044)', async () => {
    get.mockImplementation(async (url: string) => {
      if (url.includes('/patient-suggestions')) return { data: [] }
      if (url === '/api/v1/settings/online_booking') return { data: { values: Object.fromEntries(['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'].map(day => [`latest_start_${day}_minutes`, null])) } }
      if (url.includes('/free-slots?')) return { data: { slots: [] } }
      if (url === '/api/v1/auth/professionals') return { data: [{ id: 'professional-1', first_name: 'Test', last_name: 'Dentist' }] }
      if (url === '/api/v1/agenda/cabinets') return { data: [] }
      return { data: [{ ...row, contact_name: 'Cher' }] }
    })
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Cher'))
    await clickByText(wrapper, 'onlineBooking.accept')
    await wrapper.find('input[value="new"]').setValue()
    ;(wrapper.vm as unknown as { professionalId: string }).professionalId = 'professional-1'
    const fields = wrapper.findAll('input[maxlength="100"]')
    expect((fields[1]!.element as HTMLInputElement).value).toBe('')
    await clickByText(wrapper, 'onlineBooking.confirmAccept')
    expect(post).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('onlineBooking.nameRequired')
    await fields[1]!.setValue('Synthetic')
    await clickByText(wrapper, 'onlineBooking.confirmAccept')
    expect(post).toHaveBeenCalledWith('/api/v1/online_booking/requests/request-1/accept', expect.objectContaining({ first_name: 'Cher', last_name: 'Synthetic' }), { errorToast: false })
  })

  it('badges a past-slot confirmed request and requires a new future date/time on accept (#1630)', async () => {
    const pastRow = {
      ...row,
      id: 'request-past',
      start_time: '2020-01-07T09:00:00Z',
      end_time: '2020-01-07T09:30:00Z'
    }
    get.mockImplementation(async (url: string) => {
      if (url.includes('/patient-suggestions') || url.startsWith('/api/v1/patients')) return { data: [{ id: 'patient-1', first_name: 'Synthetic', last_name: 'Patient', email: 'synthetic@example.com' }] }
      if (url === '/api/v1/settings/online_booking') return { data: { values: Object.fromEntries(['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'].map(day => [`latest_start_${day}_minutes`, null])) } }
      if (url.includes('/free-slots?')) return { data: { slots: [] } }
      if (url === '/api/v1/auth/professionals') return { data: [{ id: 'professional-1', first_name: 'Test', last_name: 'Dentist' }] }
      if (url === '/api/v1/agenda/cabinets') return { data: [] }
      return { data: [pastRow, row] }
    })
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.findAll('article')).toHaveLength(2))

    // Only the past-slot row carries the "Requested time has passed" badge.
    const articles = wrapper.findAll('article')
    expect(articles[0]!.find('[data-testid="past-slot-badge"]').text()).toContain('onlineBooking.requestedTimePassed')
    expect(articles[1]!.find('[data-testid="past-slot-badge"]').exists()).toBe(false)

    // Opening Accept leaves date and time empty (required) and shows the original requested slot.
    const acceptBtn = articles[0]!.findAll('button').find(b => b.text() === 'onlineBooking.accept')
    await acceptBtn!.trigger('click')
    const dateInput = wrapper.find('input[type=date]')
    const timeInput = wrapper.find('input[type=time]')
    expect((dateInput.element as HTMLInputElement).value).toBe('')
    expect((timeInput.element as HTMLInputElement).value).toBe('')
    expect(dateInput.attributes('required')).toBeDefined()
    expect(timeInput.attributes('required')).toBeDefined()
    expect(wrapper.text()).toContain('onlineBooking.requestedSlot')

    // Link patient and professional, then try submitting empty → blocked.
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Synthetic Patient'))
    await clickByText(wrapper, 'Synthetic Patient')
    ;(wrapper.vm as unknown as { professionalId: string }).professionalId = 'professional-1'
    await clickByText(wrapper, 'onlineBooking.confirmAccept')
    expect(post).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('onlineBooking.newTimeRequired')

    // Past date/time → blocked.
    await dateInput.setValue('2020-01-08')
    await timeInput.setValue('10:00')
    await clickByText(wrapper, 'onlineBooking.confirmAccept')
    expect(post).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('onlineBooking.startInPast')

    // Future date/time → accepted with start_time in body.
    await dateInput.setValue('2030-01-08')
    await timeInput.setValue('16:30')
    await clickByText(wrapper, 'onlineBooking.confirmAccept')
    expect(post).toHaveBeenCalledWith(
      '/api/v1/online_booking/requests/request-past/accept',
      { patient_id: 'patient-1', professional_id: 'professional-1', cabinet_id: null, duration_minutes: 45, start_time: '2030-01-08T15:30:00.000Z' },
      { errorToast: false }
    )
  })

  it('warns in settings when manage links are enabled but the server cannot sign them', async () => {
    get.mockImplementation(async (url: string) => {
      if (url === '/api/v1/online_booking/settings') {
        return {
          data: {
            enabled: true,
            slot_minutes: 30,
            window_days: 30,
            min_notice_minutes: 60,
            public_url: 'https://clinic.example/p/booking/1',
            professional_id: 'professional-1',
            manage_links_enabled: true,
            manage_min_notice_hours: 24,
            manage_links_signing_configured: false,
            reasons: [{ id: 'first_visit', name_es: 'Primera visita', name_en: 'First visit', duration_minutes: 30, active: true }],
            accent_color: null,
            title_es: null,
            intro_es: null,
            title_en: null,
            intro_en: null
          }
        }
      }
      if (url === '/api/v1/settings/online_booking') return { data: { values: Object.fromEntries(['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'].map(day => [`latest_start_${day}_minutes`, null])) } }
      if (url.includes('/free-slots?')) return { data: { slots: [] } }
      if (url === '/api/v1/auth/professionals') return { data: [{ id: 'professional-1', first_name: 'Test', last_name: 'Dentist' }] }
      return { data: [] }
    })
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.find('[data-testid="manage-links-secret-warning"]').exists()).toBe(true))
    expect(wrapper.find('[data-testid="manage-links-secret-warning"]').text()).toContain('onlineBooking.manageLinksSecretMissing')
    expect(wrapper.text()).toContain('onlineBooking.manageLinksHelp')

    await clickByText(wrapper, 'onlineBooking.saveSettings')
    await vi.waitFor(() => expect(put).toHaveBeenCalled())
    const sentPayload = put.mock.calls[0]![1] as Record<string, unknown>
    expect(sentPayload).not.toHaveProperty('manage_links_signing_configured')
  })

  it('hides the manage-links signing warning when the server can sign', async () => {
    get.mockImplementation(async (url: string) => {
      if (url === '/api/v1/online_booking/settings') {
        return {
          data: {
            enabled: true,
            slot_minutes: 30,
            window_days: 30,
            min_notice_minutes: 60,
            public_url: 'https://clinic.example/p/booking/1',
            professional_id: 'professional-1',
            manage_links_enabled: true,
            manage_min_notice_hours: 24,
            manage_links_signing_configured: true,
            reasons: [{ id: 'first_visit', name_es: 'Primera visita', name_en: 'First visit', duration_minutes: 30, active: true }],
            accent_color: null,
            title_es: null,
            intro_es: null,
            title_en: null,
            intro_en: null
          }
        }
      }
      if (url === '/api/v1/settings/online_booking') return { data: { values: Object.fromEntries(['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'].map(day => [`latest_start_${day}_minutes`, null])) } }
      if (url.includes('/free-slots?')) return { data: { slots: [] } }
      if (url === '/api/v1/auth/professionals') return { data: [{ id: 'professional-1', first_name: 'Test', last_name: 'Dentist' }] }
      return { data: [] }
    })
    wrapper = await mountSuspended(RequestsPage)
    await clickByText(wrapper, 'onlineBooking.settingsTitle')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.manageLinksHelp'))
    expect(wrapper.find('[data-testid="manage-links-secret-warning"]').exists()).toBe(false)
  })

  it('disables the logo-includes-name checkbox without a logo and saves it only when changed', async () => {
    const originalFetch = globalThis.fetch
    const originalCreateObjectURL = URL.createObjectURL
    const originalRevokeObjectURL = URL.revokeObjectURL
    const fetchMock = vi.fn().mockResolvedValueOnce({ ok: false })
    globalThis.fetch = fetchMock as unknown as typeof fetch
    URL.createObjectURL = vi.fn(() => 'blob:synthetic-logo')
    URL.revokeObjectURL = vi.fn()
    try {
      wrapper = await mountSuspended(RequestsPage)
      await clickByText(wrapper, 'onlineBooking.settingsTitle')
      await vi.waitFor(() => expect(wrapper!.find('[data-testid="booking-logo-includes-name"]').exists()).toBe(true))
      expect(wrapper.text()).toContain('onlineBooking.logoIncludesName')
      expect(wrapper.text()).toContain('onlineBooking.logoIncludesNameHelp')
      const checkbox = wrapper.find('[data-testid="booking-logo-includes-name"]')
      expect((checkbox.element as HTMLInputElement).disabled).toBe(true)
      expect((checkbox.element as HTMLInputElement).checked).toBe(false)

      // Re-open when a saved logo exists and registry returns false, then toggle to true -> PATCH sent.
      get.mockImplementation(async (url: string) => {
        if (url === '/api/v1/online_booking/settings') return { data: { enabled: false, require_email_confirmation: true, confirmation_minutes: 30, slot_minutes: 30, window_days: 30, min_notice_minutes: 60, public_url: null, professional_id: null, reasons: [{ id: 'first_visit', name_es: 'Primera visita', name_en: 'First visit', duration_minutes: 30, active: true }], accent_color: null, title_es: 'Cita', intro_es: null, title_en: null, intro_en: null } }
        if (url === '/api/v1/settings/online_booking') return { data: { module: 'online_booking', settings: [], values: { logo_includes_name: false } } }
        if (url === '/api/v1/auth/professionals') return { data: [{ id: 'professional-1', first_name: 'Test', last_name: 'Dentist' }] }
        return { data: [row] }
      })
      fetchMock.mockResolvedValueOnce({ ok: true, blob: async () => new Blob(['png'], { type: 'image/png' }) })
      await clickByText(wrapper, 'onlineBooking.settingsTitle')
      await vi.waitFor(() => expect((wrapper!.find('[data-testid="booking-logo-includes-name"]').element as HTMLInputElement).disabled).toBe(false))
      await wrapper.find('[data-testid="booking-logo-includes-name"]').setValue(true)
      await clickByText(wrapper, 'onlineBooking.saveSettings')
      await vi.waitFor(() => expect(patch).toHaveBeenCalledWith(
        '/api/v1/settings/online_booking',
        { values: { logo_includes_name: true } },
        { errorToast: false }
      ))
    } finally {
      globalThis.fetch = originalFetch
      URL.createObjectURL = originalCreateObjectURL
      URL.revokeObjectURL = originalRevokeObjectURL
    }
  })

  it('skips PATCH when logo_includes_name was loaded and not changed', async () => {
    const originalFetch = globalThis.fetch
    const originalCreateObjectURL = URL.createObjectURL
    const originalRevokeObjectURL = URL.revokeObjectURL
    globalThis.fetch = vi.fn().mockResolvedValue({ ok: true, blob: async () => new Blob(['png'], { type: 'image/png' }) }) as unknown as typeof fetch
    URL.createObjectURL = vi.fn(() => 'blob:synthetic-logo')
    URL.revokeObjectURL = vi.fn()
    try {
      get.mockImplementation(async (url: string) => {
        if (url === '/api/v1/online_booking/settings') return { data: { enabled: false, require_email_confirmation: true, confirmation_minutes: 30, slot_minutes: 30, window_days: 30, min_notice_minutes: 60, public_url: null, professional_id: null, reasons: [{ id: 'first_visit', name_es: 'Primera visita', name_en: 'First visit', duration_minutes: 30, active: true }], accent_color: null, title_es: 'Cita', intro_es: null, title_en: null, intro_en: null } }
        if (url === '/api/v1/settings/online_booking') return { data: { module: 'online_booking', settings: [], values: { logo_includes_name: true } } }
        if (url === '/api/v1/auth/professionals') return { data: [{ id: 'professional-1', first_name: 'Test', last_name: 'Dentist' }] }
        return { data: [row] }
      })
      wrapper = await mountSuspended(RequestsPage)
      await clickByText(wrapper, 'onlineBooking.settingsTitle')
      await vi.waitFor(() => expect((wrapper!.find('[data-testid="booking-logo-includes-name"]').element as HTMLInputElement).disabled).toBe(false))
      expect((wrapper.find('[data-testid="booking-logo-includes-name"]').element as HTMLInputElement).checked).toBe(true)
      await clickByText(wrapper, 'onlineBooking.saveSettings')
      await vi.waitFor(() => expect(put).toHaveBeenCalledTimes(1))
      expect(patch).not.toHaveBeenCalled()
    } finally {
      globalThis.fetch = originalFetch
      URL.createObjectURL = originalCreateObjectURL
      URL.revokeObjectURL = originalRevokeObjectURL
    }
  })

  it('disables the checkbox and skips PATCH if reading /api/v1/settings/online_booking fails', async () => {
    const originalFetch = globalThis.fetch
    const originalCreateObjectURL = URL.createObjectURL
    const originalRevokeObjectURL = URL.revokeObjectURL
    globalThis.fetch = vi.fn().mockResolvedValue({ ok: true, blob: async () => new Blob(['png'], { type: 'image/png' }) }) as unknown as typeof fetch
    URL.createObjectURL = vi.fn(() => 'blob:synthetic-logo')
    URL.revokeObjectURL = vi.fn()
    try {
      get.mockImplementation(async (url: string) => {
        if (url === '/api/v1/online_booking/settings') return { data: { enabled: false, require_email_confirmation: true, confirmation_minutes: 30, slot_minutes: 30, window_days: 30, min_notice_minutes: 60, public_url: null, professional_id: null, reasons: [{ id: 'first_visit', name_es: 'Primera visita', name_en: 'First visit', duration_minutes: 30, active: true }], accent_color: null, title_es: 'Cita', intro_es: null, title_en: null, intro_en: null } }
        if (url === '/api/v1/settings/online_booking') throw new Error('network error')
        if (url === '/api/v1/auth/professionals') return { data: [{ id: 'professional-1', first_name: 'Test', last_name: 'Dentist' }] }
        return { data: [row] }
      })
      wrapper = await mountSuspended(RequestsPage)
      await clickByText(wrapper, 'onlineBooking.settingsTitle')
      await vi.waitFor(() => expect(wrapper!.find('img[src="blob:synthetic-logo"]').exists()).toBe(true))
      const checkbox = wrapper.find('[data-testid="booking-logo-includes-name"]')
      expect((checkbox.element as HTMLInputElement).disabled).toBe(true)
      await clickByText(wrapper, 'onlineBooking.saveSettings')
      await vi.waitFor(() => expect(put).toHaveBeenCalledTimes(1))
      expect(patch).not.toHaveBeenCalled()
    } finally {
      globalThis.fetch = originalFetch
      URL.createObjectURL = originalCreateObjectURL
      URL.revokeObjectURL = originalRevokeObjectURL
    }
  })

  it('skips PATCH when logo_includes_name is true and loading the saved logo fails or is still pending', async () => {
    const originalFetch = globalThis.fetch
    globalThis.fetch = vi.fn().mockRejectedValue(new Error('logo fetch failed')) as unknown as typeof fetch
    try {
      get.mockImplementation(async (url: string) => {
        if (url === '/api/v1/online_booking/settings') return { data: { enabled: false, require_email_confirmation: true, confirmation_minutes: 30, slot_minutes: 30, window_days: 30, min_notice_minutes: 60, public_url: null, professional_id: null, reasons: [{ id: 'first_visit', name_es: 'Primera visita', name_en: 'First visit', duration_minutes: 30, active: true }], accent_color: null, title_es: 'Cita', intro_es: null, title_en: null, intro_en: null } }
        if (url === '/api/v1/settings/online_booking') return { data: { module: 'online_booking', settings: [], values: { logo_includes_name: true } } }
        if (url === '/api/v1/auth/professionals') return { data: [{ id: 'professional-1', first_name: 'Test', last_name: 'Dentist' }] }
        return { data: [row] }
      })
      wrapper = await mountSuspended(RequestsPage)
      await clickByText(wrapper, 'onlineBooking.settingsTitle')
      await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.rules'))
      expect((wrapper.find('[data-testid="booking-logo-includes-name"]').element as HTMLInputElement).checked).toBe(true)
      expect((wrapper.find('[data-testid="booking-logo-includes-name"]').element as HTMLInputElement).disabled).toBe(true)
      await clickByText(wrapper, 'onlineBooking.saveSettings')
      await vi.waitFor(() => expect(put).toHaveBeenCalledTimes(1))
      expect(patch).not.toHaveBeenCalled()
    } finally {
      globalThis.fetch = originalFetch
    }
  })
})
