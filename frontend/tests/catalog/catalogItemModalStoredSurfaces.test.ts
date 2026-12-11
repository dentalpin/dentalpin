import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { computed } from 'vue'
import { afterAll, describe, expect, it, vi } from 'vitest'
import CatalogItemModal from '../../module_layers/catalog/frontend/components/catalog/CatalogItemModal.vue'

// #1530: a watcher on the odontogram type re-derived "Requires surfaces" and
// the clinical category whenever an opening loaded the stored mapping. Saving
// an untouched item sent changed values; on a system veneer that changed the
// locked requires_surfaces and the save was refused with 403.

const { get } = vi.hoisted(() => ({ get: vi.fn(async () => ({ data: [] })) }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), patch: vi.fn(), put: vi.fn(), del: vi.fn(), raw: vi.fn() }))
// CI's frontend-test registers no module layers: provide the layer
// composables as globals.
vi.stubGlobal('useCatalog', () => ({ formatPrice: (p: number) => String(p) }))
vi.stubGlobal('useVatTypes', () => ({
  vatTypeOptions: computed(() => []),
  defaultVatType: computed(() => undefined),
  fetchVatTypes: async () => {}
}))
afterAll(() => vi.unstubAllGlobals())

interface ModalVm {
  activeTab: string
  formData: { internal_code?: string, requires_surfaces?: boolean }
  itemName: string
  handleSubmit: () => void
}

type Wrapper = Awaited<ReturnType<typeof mountSuspended>>

const categories = [{ id: 'cat1', key: 'restauradora', names: { es: 'Restauradora', en: 'Restorative' } }]

// As the seed stores REST-VEN-COMP: a surface type with requires_surfaces off.
const veneer = {
  id: 'v',
  internal_code: 'REST-VEN-COMP',
  category_id: 'cat1',
  names: { es: 'Carilla', en: 'Veneer' },
  default_price: 300,
  cost_price: 0,
  pricing_strategy: 'flat',
  default_duration_minutes: 60,
  requires_appointment: true,
  vat_type_id: null,
  treatment_scope: 'tooth',
  is_diagnostic: false,
  requires_surfaces: false,
  is_active: true,
  is_system: true,
  sessions: [],
  odontogram_mapping: {
    id: 'm',
    odontogram_treatment_type: 'veneer',
    clinical_category: 'estetica',
    visualization_rules: [],
    visualization_config: {}
  }
}
const clinicVeneer = { ...veneer, id: 'cv', internal_code: 'MY-VEN', is_system: false }

// Mounted closed, as on the settings page, then opened.
async function mountClosed(): Promise<Wrapper> {
  // System items render a UTooltip, which needs a provider outside UApp.
  const wrapper = await mountSuspended(CatalogItemModal, {
    props: { open: false, item: null, categories, loading: false },
    global: { stubs: { UTooltip: { template: '<div><slot /></div>' } } }
  })
  await flushPromises()
  return wrapper
}

async function openWith(wrapper: Wrapper, item: typeof veneer | null) {
  await wrapper.setProps({ open: false })
  await flushPromises()
  await wrapper.setProps({ item, open: true })
  await flushPromises()
  return wrapper.vm as unknown as ModalVm
}

async function pickType(wrapper: Wrapper, vm: ModalVm, type: string) {
  vm.activeTab = 'clinical'
  await flushPromises()
  const select = wrapper.findAllComponents({ name: 'USelect' }).find((c) => {
    const items = c.props('items') as Array<{ value?: string }> | undefined
    return items?.some(i => i.value === 'veneer')
  })
  expect(select).toBeTruthy()
  select!.vm.$emit('update:modelValue', type)
  await flushPromises()
}

function saved(wrapper: Wrapper): Record<string, unknown> {
  const events = wrapper.emitted('save') as Record<string, unknown>[][]
  return events[events.length - 1]![0]!
}

describe('CatalogItemModal keeps stored surfaces and category (#1530)', () => {
  it('saving an untouched system veneer sends its stored values', async () => {
    const wrapper = await mountClosed()
    const vm = await openWith(wrapper, veneer)
    vm.handleSubmit()
    const payload = saved(wrapper)
    expect(payload.requires_surfaces).toBe(false)
    expect(payload.odontogram_mapping).toEqual({ odontogram_treatment_type: 'veneer', clinical_category: 'estetica' })
  })

  it('saving an untouched clinic item keeps a hand-set switch and category', async () => {
    const wrapper = await mountClosed()
    // Another item first, so the type changes between openings.
    const filling = { ...clinicVeneer, id: 'f', odontogram_mapping: { ...veneer.odontogram_mapping, odontogram_treatment_type: 'filling_composite' } }
    await openWith(wrapper, filling)
    const vm = await openWith(wrapper, clinicVeneer)
    vm.handleSubmit()
    const payload = saved(wrapper)
    expect(payload.requires_surfaces).toBe(false)
    expect(payload.odontogram_mapping).toEqual({ odontogram_treatment_type: 'veneer', clinical_category: 'estetica' })
  })

  it('picking a type on create derives the switch and the category', async () => {
    const wrapper = await mountClosed()
    const vm = await openWith(wrapper, null)
    vm.formData.internal_code = 'NEW-VEN'
    vm.itemName = 'Carilla'
    await pickType(wrapper, vm, 'veneer')
    vm.handleSubmit()
    const payload = (wrapper.emitted('create') as Record<string, unknown>[][])[0]![0]!
    expect(payload.requires_surfaces).toBe(true)
    expect(payload.odontogram_mapping).toEqual({ odontogram_treatment_type: 'veneer', clinical_category: 'restauradora' })
  })

  it('picking another type on a clinic item edit re-derives them', async () => {
    const wrapper = await mountClosed()
    const vm = await openWith(wrapper, { ...clinicVeneer, requires_surfaces: true, odontogram_mapping: { ...veneer.odontogram_mapping, odontogram_treatment_type: 'root_canal_full', clinical_category: 'endodoncia' } })
    await pickType(wrapper, vm, 'veneer')
    vm.handleSubmit()
    const payload = saved(wrapper)
    expect(payload.requires_surfaces).toBe(true)
    expect(payload.odontogram_mapping).toEqual({ odontogram_treatment_type: 'veneer', clinical_category: 'restauradora' })
  })

  it('picking a type on a system item leaves the locked switch alone', async () => {
    const wrapper = await mountClosed()
    const vm = await openWith(wrapper, { ...veneer, odontogram_mapping: { ...veneer.odontogram_mapping, odontogram_treatment_type: 'root_canal_full', clinical_category: 'endodoncia' } })
    await pickType(wrapper, vm, 'veneer')
    vm.handleSubmit()
    const payload = saved(wrapper)
    expect(payload.requires_surfaces).toBe(false)
    expect(payload.odontogram_mapping).toEqual({ odontogram_treatment_type: 'veneer', clinical_category: 'restauradora' })
  })
})
