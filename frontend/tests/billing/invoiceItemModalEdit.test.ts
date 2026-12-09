import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterAll, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises } from '@vue/test-utils'
import InvoiceItemModal from '#module-layers/billing/frontend/components/billing/InvoiceItemModal.vue'

// #1465: the edit modal lets you pick another treatment and change the tooth
// and surfaces, but the update payload left them out, so the draft line kept
// its old catalog link, tooth and surfaces while the modal said "updated".

const { get } = vi.hoisted(() => ({ get: vi.fn(async () => ({ data: [] })) }))
const { put } = vi.hoisted(() => ({ put: vi.fn(async (_url: string, _body?: unknown, _opts?: unknown) => ({ data: {} })) }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('es') }))
// useCatalog / useInvoices live in module layers, which CI's frontend-test
// does not register, so they are global stubs there. With layers registered
// the real useInvoices runs against the mocked useApi: assert on its PUT.
vi.stubGlobal('useCatalog', () => ({
  getItemName: (item: { names: Record<string, string> }) => item.names.es,
  formatPrice: (n: number) => String(n)
}))
vi.stubGlobal('useInvoices', () => ({
  addItem: vi.fn(),
  updateItem: (invoiceId: string, itemId: string, data: unknown) =>
    put(`/api/v1/billing/invoices/${invoiceId}/items/${itemId}`, data)
}))
afterAll(() => vi.unstubAllGlobals())

const endo = { id: 'endo', internal_code: 'ENDO', names: { es: 'Endodoncia' }, default_price: 300 }

const TreatmentVisualSelector = defineComponent({
  emits: ['update:modelValue'],
  setup(_, { emit }) {
    return () => h('button', { 'type': 'button', 'data-test': 'pick', 'onClick': () => emit('update:modelValue', endo) })
  }
})

const line = {
  id: 'line1',
  invoice_id: 'inv1',
  budget_item_id: null,
  catalog_item_id: 'filling',
  description: 'Obturación',
  internal_code: null,
  unit_price: 80,
  quantity: 1,
  discount_type: null,
  discount_value: null,
  vat_type_id: null,
  vat_rate: 0,
  vat_exempt_reason: null,
  line_subtotal: 80,
  line_discount: 0,
  line_tax: 0,
  line_total: 80,
  tooth_number: 16,
  surfaces: ['O'],
  display_order: 0,
  catalog_item: { id: 'filling', internal_code: 'OBT', names: { es: 'Obturación' }, default_price: 80 }
}

interface ModalVm {
  form: { tooth_number?: number | string, surfaces?: string[] }
  toggleSurface: (s: string) => void
  handleSubmit: () => Promise<void>
}

async function openEdit() {
  const wrapper = await mountSuspended(InvoiceItemModal, {
    props: { open: false, invoiceId: 'inv1', editItem: line },
    global: { stubs: { TreatmentVisualSelector, UModal: { template: '<div><slot name="content" /></div>' } } }
  })
  // The form is populated when the modal opens.
  await wrapper.setProps({ open: true })
  await flushPromises()
  return wrapper
}

describe('InvoiceItemModal edit (#1465)', () => {
  it('sends a changed treatment, tooth and surfaces', async () => {
    put.mockClear()
    const wrapper = await openEdit()
    await wrapper.find('[data-test="pick"]').trigger('click')
    const vm = wrapper.vm as unknown as ModalVm
    vm.form.tooth_number = 26
    vm.toggleSurface('O')
    vm.toggleSurface('M')
    vm.toggleSurface('D')
    await vm.handleSubmit()

    expect(put).toHaveBeenCalledTimes(1)
    expect(put.mock.calls[0]![0]).toBe('/api/v1/billing/invoices/inv1/items/line1')
    expect(put.mock.calls[0]![1]).toEqual(expect.objectContaining({
      description: 'Endodoncia',
      catalog_item_id: 'endo',
      unit_price: 300,
      tooth_number: 26,
      surfaces: ['M', 'D']
    }))
  })

  it('clears an emptied tooth with null instead of dropping the key', async () => {
    put.mockClear()
    const wrapper = await openEdit()
    const vm = wrapper.vm as unknown as ModalVm
    // An emptied number input gives '' under v-model.number.
    vm.form.tooth_number = ''
    vm.toggleSurface('O')
    await vm.handleSubmit()

    expect(put.mock.calls[0]![0]).toBe('/api/v1/billing/invoices/inv1/items/line1')
    expect(put.mock.calls[0]![1]).toEqual(expect.objectContaining({
      catalog_item_id: 'filling',
      tooth_number: null,
      surfaces: null
    }))
  })
})
