import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useProcurement } from '#module-layers/purchase_orders/frontend/composables/useProcurement'
import OrdersPage from '#module-layers/purchase_orders/frontend/pages/procurement/orders/index.vue'
import ItemsPage from '#module-layers/purchase_orders/frontend/pages/procurement/items/index.vue'

/**
 * #1375: the order and supplier-item forms filled their pickers from one
 * request of 100 rows (sorted by name), so the 101st inventory item or
 * supplier could not be picked. The pickers must reach every row by
 * searching on the server, and keep the picked row's label.
 */
const { get } = vi.hoisted(() => ({ get: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: { value: 'en' } }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
// CI's frontend-test registers no module layers, so the layer composable is
// not auto-imported there: provide it as a global (it still goes through the
// mocked useApi above).
vi.stubGlobal('useProcurement', useProcurement)
afterAll(() => vi.unstubAllGlobals())

const LAST_ITEM = { id: 'item-last', name: 'Zirconia blocks' }
const LAST_SUPPLIER = { id: 'sup-last', name: 'Zeta Dental' }
const items = [
  ...Array.from({ length: 104 }, (_, i) => ({ id: `item-${i}`, name: `Item ${String(i).padStart(3, '0')}` })),
  LAST_ITEM
]
const suppliers = [
  ...Array.from({ length: 104 }, (_, i) => ({ id: `sup-${i}`, name: `Supplier ${String(i).padStart(3, '0')}` })),
  LAST_SUPPLIER
]

function page<T extends { name: string }>(rows: T[], query: Record<string, unknown> = {}) {
  const search = String(query.search ?? '').toLowerCase()
  const size = Number(query.page_size ?? 20)
  const number = Number(query.page ?? 1)
  const hits = rows.filter(r => r.name.toLowerCase().includes(search))
  return { data: hits.slice((number - 1) * size, number * size), total: hits.length, page: number, page_size: size }
}

function respond(url: string, opts: { query?: Record<string, unknown> } = {}) {
  if (url === '/api/v1/inventory/') return Promise.resolve(page(items, opts.query))
  if (url === '/api/v1/suppliers') return Promise.resolve(page(suppliers, opts.query))
  if (url === `/api/v1/inventory/${LAST_ITEM.id}`) return Promise.resolve({ data: LAST_ITEM })
  if (url === `/api/v1/suppliers/${LAST_SUPPLIER.id}`) return Promise.resolve({ data: LAST_SUPPLIER })
  return Promise.resolve({ data: [], total: 0, page: 1, page_size: 20 })
}

// Render the modal body in place so its pickers can be reached.
const stubs = {
  UModal: { props: ['open'], template: '<div v-if="open" class="modal-stub"><slot name="content" /></div>' }
}

type Picker = VueWrapper<any> // eslint-disable-line @typescript-eslint/no-explicit-any

// The pickers inside the open form, whatever select component renders them.
function pickers(wrapper: VueWrapper): Picker[] {
  const modal = wrapper.find('.modal-stub')
  return [
    ...modal.findAllComponents({ name: 'USelectMenu' }),
    ...modal.findAllComponents({ name: 'USelect' })
  ] as Picker[]
}

async function typeInto(picker: Picker, text: string) {
  picker.vm.$emit('update:searchTerm', text)
  picker.vm.$emit('update:open', true)
  await new Promise(resolve => setTimeout(resolve, 300))
  await flushPromises()
}

const labels = (picker: Picker) => (picker.props('items') as { label: string }[]).map(o => o.label)

describe('procurement pickers reach every row (#1375)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    get.mockImplementation(respond)
  })
  afterEach(() => wrapper?.unmount())

  it('order form: finds and keeps the 105th item and supplier', async () => {
    wrapper = await mountSuspended(OrdersPage, { global: { stubs } })
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      showCreate: boolean
      createForm: { supplier_id: string, lines: { inventory_item_id: string }[] }
    }
    vm.showCreate = true
    await flushPromises()

    const [supplierPicker, itemPicker] = pickers(wrapper)
    expect(supplierPicker && itemPicker).toBeTruthy()

    await typeInto(itemPicker!, 'zircon')
    expect(labels(itemPicker!)).toContain(LAST_ITEM.name)
    await typeInto(supplierPicker!, 'zeta')
    expect(labels(supplierPicker!)).toContain(LAST_SUPPLIER.name)

    itemPicker!.vm.$emit('update:modelValue', LAST_ITEM.id)
    supplierPicker!.vm.$emit('update:modelValue', LAST_SUPPLIER.id)
    await flushPromises()
    expect(vm.createForm.lines[0]!.inventory_item_id).toBe(LAST_ITEM.id)
    expect(vm.createForm.supplier_id).toBe(LAST_SUPPLIER.id)

    // A new search that no longer matches keeps the picked label.
    await typeInto(itemPicker!, 'Item 00')
    expect(labels(itemPicker!)).toContain(LAST_ITEM.name)

    // Cancel and reopen: the form keeps its values, the remounted pickers
    // look the labels up by id.
    vm.showCreate = false
    await flushPromises()
    vm.showCreate = true
    await flushPromises()
    const [supplierAgain, itemAgain] = pickers(wrapper)
    expect(labels(itemAgain!)).toContain(LAST_ITEM.name)
    expect(labels(supplierAgain!)).toContain(LAST_SUPPLIER.name)
  })

  it('supplier-item form: finds the 105th item and supplier', async () => {
    wrapper = await mountSuspended(ItemsPage, { global: { stubs } })
    await flushPromises()
    const vm = wrapper.vm as unknown as { showForm: boolean, form: { supplier_id: string, inventory_item_id: string } }
    vm.showForm = true
    await flushPromises()

    const [supplierPicker, itemPicker] = pickers(wrapper)
    await typeInto(itemPicker!, 'zircon')
    expect(labels(itemPicker!)).toContain(LAST_ITEM.name)
    await typeInto(supplierPicker!, 'zeta')
    expect(labels(supplierPicker!)).toContain(LAST_SUPPLIER.name)

    itemPicker!.vm.$emit('update:modelValue', LAST_ITEM.id)
    await flushPromises()
    expect(vm.form.inventory_item_id).toBe(LAST_ITEM.id)
  })
})
