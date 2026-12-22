import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import LabOrdersPage from '#module-layers/lab_orders/frontend/pages/lab-orders/index.vue'

// #1428: tooth, impression, antagonist, shade, notes and received date
// were stored but the list page never rendered them. Clicking an order's
// "details" button now opens a read-only view with every stored field.
// The page imports useLabOrders relatively, so mocking the core useApi is
// enough without module layers registered (CI frontend-test).

const { get } = vi.hoisted(() => ({ get: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

const order = {
  id: 'o-1',
  clinic_id: 'c-1',
  patient_id: 'p-1',
  patient_name: 'Ana García',
  lab_contact_id: 'l-1',
  lab_contact_name: 'Lab Dental Norte',
  work_type: 'crown',
  tooth_reference: '16',
  impression_type: 'digital_scan',
  antagonist_info: 'Upper scan attached',
  shade: 'A2',
  status: 'received',
  sent_date: '2026-11-20',
  expected_date: '2026-11-30',
  received_date: '2026-11-28',
  notes: 'Zirconia, light occlusion',
  created_by: null,
  created_at: '2026-11-20T09:00:00Z',
  updated_at: '2026-11-28T09:00:00Z'
}
const bare = {
  ...order,
  id: 'o-2',
  work_type: 'orthodontic',
  tooth_reference: null,
  impression_type: null,
  antagonist_info: null,
  shade: null,
  status: 'sent',
  expected_date: null,
  received_date: null,
  notes: null
}

const ModalStub = {
  name: 'UModal',
  props: ['open'],
  template: '<div v-if="open" data-stub="UModal"><slot name="content" /></div>'
}

async function mountPage() {
  const w = await mountSuspended(LabOrdersPage, { global: { stubs: { UModal: ModalStub } } })
  await flushPromises()
  return w
}

const detail = (w: VueWrapper, key: string) => w.find(`[data-testid="lab-order-detail-${key}"]`).text()

describe('Lab order details (#1428)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    get.mockResolvedValue({ data: [order, bare], total: 2, page: 1, page_size: 20 })
  })
  afterEach(() => wrapper?.unmount())

  it('shows every stored field of the clicked order', async () => {
    wrapper = await mountPage()
    expect(wrapper.find('[data-testid="lab-order-details"]').exists()).toBe(false)

    const button = wrapper.find('[data-testid="lab-order-details-o-1"]')
    expect(button.exists()).toBe(true)
    await button.trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="lab-order-details"]').exists()).toBe(true)
    expect(detail(wrapper, 'patient')).toBe('Ana García')
    expect(detail(wrapper, 'lab')).toBe('Lab Dental Norte')
    expect(detail(wrapper, 'workType')).toBe('labOrders.workTypes.crown')
    expect(detail(wrapper, 'tooth')).toBe('16')
    expect(detail(wrapper, 'impressionType')).toBe('labOrders.impressionTypes.digital_scan')
    expect(detail(wrapper, 'antagonistInfo')).toBe('Upper scan attached')
    expect(detail(wrapper, 'shade')).toBe('A2')
    expect(detail(wrapper, 'status')).toBe('labOrders.statuses.received')
    expect(detail(wrapper, 'sentDate')).toBe('2026-11-20')
    expect(detail(wrapper, 'expectedDate')).toBe('2026-11-30')
    expect(detail(wrapper, 'receivedDate')).toBe('2026-11-28')
    expect(detail(wrapper, 'notes')).toBe('Zirconia, light occlusion')
  })

  it('shows a dash for empty optional fields and closes again', async () => {
    wrapper = await mountPage()
    await wrapper.find('[data-testid="lab-order-details-o-2"]').trigger('click')
    await flushPromises()

    for (const key of ['tooth', 'impressionType', 'antagonistInfo', 'shade', 'expectedDate', 'receivedDate', 'notes']) {
      expect(detail(wrapper, key)).toBe('—')
    }
    expect(detail(wrapper, 'status')).toBe('labOrders.statuses.sent')

    const close = wrapper.findAll('[data-testid="lab-order-details"] button').find(b => b.text() === 'labOrders.close')
    await close!.trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="lab-order-details"]').exists()).toBe(false)
  })

  // #1729: the work type column printed the stored code ("crown").
  it('shows the work type in the list translated, not as the raw code', async () => {
    wrapper = await mountPage()
    const cells = wrapper.findAll('tbody tr').map(r => r.findAll('td').map(td => td.text()))
    expect(cells.map(row => row[2])).toEqual(['labOrders.workTypes.crown', 'labOrders.workTypes.orthodontic'])
  })
})
