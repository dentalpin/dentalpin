import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { VueWrapper } from '@vue/test-utils'
import RequestsPage from '#module-layers/online_booking/frontend/pages/online-booking/index.vue'

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useClinic', () => () => ({ currentClinic: ref({ timezone: 'Europe/Madrid' }) }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))

const base = {
  start_time: '2030-01-07T09:00:00Z', end_time: '2030-01-07T09:30:00Z', default_duration_minutes: 30,
  contact_email: 'synthetic@example.com', contact_phone: null, reason: 'checkup'
}
const pending = { ...base, id: 'p1', status: 'confirmed', contact_name: 'Pending Person' }
const accepted = {
  ...base, id: 'a1', status: 'accepted', contact_name: 'Accepted Person',
  decided_at: '2030-01-01T10:00:00Z', decided_by_name: 'Test Dentist', appointment_id: 'appt-1'
}
const rejected = {
  ...base, id: 'r1', status: 'rejected', contact_name: 'Rejected Person',
  decided_at: '2030-01-01T10:00:00Z', rejection_message: 'Synthetic rejection text', appointment_id: null
}
const purged = { ...accepted, id: 'a2', contact_name: null, contact_email: null, appointment_id: null }

describe('online booking handled history', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    get.mockImplementation(async (_url: string, options?: { query?: { status?: string } }) => {
      const status = options?.query?.status ?? 'pending'
      const data = { pending: [pending], accepted: [accepted, purged], rejected: [rejected], expired: [] }[status] ?? []
      return { data, page: 1, page_size: 50, total: data.length }
    })
  })
  afterEach(() => wrapper?.unmount())

  async function openTab(status: string) {
    await wrapper!.find(`[data-testid="filter-${status}"]`).trigger('click')
  }

  it('keeps the pending tab as before and switches tabs with the status filter', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Pending Person'))
    expect(get).toHaveBeenCalledWith('/api/v1/online_booking/requests', expect.objectContaining({ query: { page: 1 } }))
    expect(wrapper.text()).toContain('onlineBooking.accept')

    await openTab('rejected')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Rejected Person'))
    expect(get).toHaveBeenLastCalledWith('/api/v1/online_booking/requests', expect.objectContaining({ query: { page: 1, status: 'rejected' } }))
    expect(wrapper.text()).toContain('Synthetic rejection text')
    expect(wrapper.text()).not.toContain('Pending Person')
    expect(wrapper.findAll('button').some(b => b.text() === 'onlineBooking.accept')).toBe(false)
    expect(wrapper.findAll('button').some(b => b.text() === 'onlineBooking.reject')).toBe(false)

    await openTab('expired')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('onlineBooking.history.emptyTitle'))

    await openTab('pending')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Pending Person'))
  })

  it('links accepted rows to the appointment in the agenda and shows who decided', async () => {
    wrapper = await mountSuspended(RequestsPage)
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Pending Person'))
    await openTab('accepted')
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Accepted Person'))
    const links = wrapper.findAll('[data-testid="appointment-link"]')
    expect(links).toHaveLength(1)
    expect(links[0]!.attributes('href')).toBe('/appointments?highlight=appt-1&date=2030-01-07')
    expect(wrapper.text()).toContain('Test Dentist')
    expect(wrapper.text()).toContain('onlineBooking.history.contactRemoved')
  })
})
