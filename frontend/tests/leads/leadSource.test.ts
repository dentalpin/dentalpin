import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { VueWrapper } from '@vue/test-utils'
import LeadsPage from '#module-layers/leads/frontend/pages/leads/index.vue'

/**
 * An enquiry can arrive from somewhere other than the website form — a phone
 * assistant, a chat (#1548). The card says so, because such an enquiry may
 * carry no email and the front desk should not go looking for a form. A web
 * enquiry, and one with no stated source (older rows, manual leads), get no
 * label: on a queue that is mostly the form it would only be noise.
 */
const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), patch: vi.fn(), put: vi.fn(), del: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))

const base = {
  clinic_id: 'clinic-1', motive: 'Book an appointment', description: null, availability_days: null,
  availability_slot: null, status: 'new', patient_id: null, converted_at: null,
  created_at: '2030-01-07T09:00:00Z', updated_at: '2030-01-07T09:00:00Z'
}
const leads = [
  { ...base, id: 'lead-web', full_name: 'Web Person', phone: '+34600000001', email: 'synthetic@example.com', source: 'web' },
  { ...base, id: 'lead-phone', full_name: 'Phone Person', phone: '+34600000002', email: null, source: 'phone' },
  { ...base, id: 'lead-manual', full_name: 'Manual Person', phone: '+34600000003', email: null, source: null }
]

describe('lead source label', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    get.mockResolvedValue({ data: leads, page: 1, page_size: 20, total: leads.length })
  })
  afterEach(() => {
    wrapper?.unmount()
    vi.restoreAllMocks()
  })

  it('labels only the enquiries that did not come from the website form', async () => {
    // The drawer, the modal and the week strip are auto-imported from the
    // module layer at build time; they are not what this test is about.
    wrapper = await mountSuspended(LeadsPage, {
      global: { stubs: { LeadAvailabilityWeek: true, LeadConvertDrawer: true, LeadEditModal: true } }
    })
    await vi.waitFor(() => expect(wrapper!.text()).toContain('Phone Person'))
    expect(wrapper.text()).toContain('Web Person')
    expect(wrapper.text()).toContain('Manual Person')

    const labels = wrapper.findAll('[data-testid="lead-source-badge"]').map(badge => badge.text())
    // The list renders each lead as a row and as a card (one per breakpoint).
    expect(labels.length).toBeGreaterThan(0)
    expect(new Set(labels)).toEqual(new Set(['leads.source.phone']))
  })
})
