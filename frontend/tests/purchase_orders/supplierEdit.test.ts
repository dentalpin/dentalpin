import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, describe, expect, it, vi } from 'vitest'
import { useProcurement } from '#module-layers/purchase_orders/frontend/composables/useProcurement'
import SuppliersPage from '#module-layers/purchase_orders/frontend/pages/procurement/suppliers/index.vue'

/**
 * #1462: the supplier edit dialog shows an editable Name field, but the
 * edit branch of save() left `name` out of the PATCH body. The toast said
 * "updated" and the old name stayed. Every field the form shows must be sent.
 */
const { get, patch } = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), patch, del: vi.fn(), raw: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: { value: 'en' } }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
// CI's frontend-test registers no module layers, so the layer composable is
// not auto-imported there: provide it as a global (it still goes through the
// mocked useApi above).
vi.stubGlobal('useProcurement', useProcurement)
afterAll(() => vi.unstubAllGlobals())

const SUPPLIER = {
  id: 'sup-1',
  clinic_id: 'clinic-1',
  name: 'Dental Depot',
  contact_type: 'supplier',
  phone: '600111222',
  email: 'orders@depot.example',
  address: 'Calle Mayor 1',
  notes: 'Ring before noon',
  is_active: true,
  website: 'https://depot.example',
  payment_terms: 'Net 30',
  lead_time_days: 5,
  is_preferred: true
}

describe('supplier edit dialog (#1462)', () => {
  it('sends the new name and every other form field on save', async () => {
    get.mockResolvedValue({ data: [SUPPLIER], total: 1, page: 1, page_size: 20 })
    patch.mockResolvedValue({ data: { ...SUPPLIER, name: 'Dental Depot S.L.' } })

    const wrapper = await mountSuspended(SuppliersPage)
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      openEdit: (s: typeof SUPPLIER) => void
      save: () => Promise<void>
      form: { name: string }
    }
    vm.openEdit(SUPPLIER)
    vm.form.name = 'Dental Depot S.L.'
    await vm.save()
    await flushPromises()

    expect(patch).toHaveBeenCalledTimes(1)
    const [url, body] = patch.mock.calls[0]!
    expect(url).toBe('/api/v1/suppliers/sup-1')
    expect(body).toEqual({
      name: 'Dental Depot S.L.',
      phone: '600111222',
      email: 'orders@depot.example',
      address: 'Calle Mayor 1',
      notes: 'Ring before noon',
      website: 'https://depot.example',
      payment_terms: 'Net 30',
      lead_time_days: 5,
      is_preferred: true
    })
    wrapper.unmount()
  })
})
