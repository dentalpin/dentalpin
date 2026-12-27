import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { computed } from 'vue'
import PaymentsPage from '#module-layers/payments/frontend/pages/payments/index.vue'

// The patient name on the Payments list opens the patient record on
// Administration > Payments, only for users who can read patients.

const { canRead, get } = vi.hoisted(() => {
  const canRead = { value: true }
  const payment = {
    id: 'pay-1',
    clinic_id: 'clinic-1',
    patient_id: 'pat-1',
    amount: 50,
    currency: 'EUR',
    method: 'cash',
    payment_date: '2026-12-01',
    recorded_by: 'u-1',
    created_at: '2026-12-01T10:00:00Z',
    updated_at: '2026-12-01T10:00:00Z',
    allocations: [],
    refunded_total: 0,
    net_amount: 50,
    patient: { id: 'pat-1', first_name: 'Ana', last_name: 'Test' }
  }
  const get = vi.fn(async () => ({ data: [payment], total: 1, page: 1, page_size: 20 }))
  return { canRead, get }
})

mockNuxtImport('useApi', () => () => ({
  get,
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  del: vi.fn()
}))
mockNuxtImport('usePermissions', () => () => ({
  can: (permission: string) => permission === 'patients.read' ? canRead.value : true,
  isAdmin: computed(() => true)
}))

beforeEach(() => {
  get.mockClear()
  canRead.value = true
})

afterEach(() => {
  document.body.innerHTML = ''
})

describe('Payments list patient link', () => {
  it('links the patient name to the Administration > Payments tab', async () => {
    const wrapper = await mountSuspended(PaymentsPage)
    await flushPromises()
    const links = wrapper.findAll('a[href*="/patients/pat-1"]')
    expect(links.length).toBeGreaterThan(0)
    for (const link of links) {
      expect(link.attributes('href')).toBe('/patients/pat-1?tab=administration&adminMode=payments')
      expect(link.text()).toBe('Test, Ana')
    }
  })

  it('keeps the name as plain text without patients.read', async () => {
    canRead.value = false
    const wrapper = await mountSuspended(PaymentsPage)
    await flushPromises()
    expect(wrapper.findAll('a[href*="/patients/"]')).toHaveLength(0)
    expect(wrapper.text()).toContain('Test, Ana')
  })
})
