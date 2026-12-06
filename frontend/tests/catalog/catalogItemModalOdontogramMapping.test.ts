import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { computed } from 'vue'
import { afterAll, describe, expect, it, vi } from 'vitest'
import CatalogItemModal from '../../module_layers/catalog/frontend/components/catalog/CatalogItemModal.vue'

// #1463: picking "No odontogram mapping" left the key out of the PUT body,
// which the server reads as "unchanged", so the mapping could not be removed.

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
  odontogramType: string | undefined
  handleSubmit: () => void
}

const categories = [{ id: 'cat1', key: 'endodontics', names: { es: 'Endodoncia', en: 'Endodontics' } }]

const rootCanal = {
  id: 'rc',
  internal_code: 'ENDO-1',
  category_id: 'cat1',
  names: { es: 'Endodoncia', en: 'Root canal' },
  default_price: 200,
  cost_price: 0,
  pricing_strategy: 'flat',
  default_duration_minutes: 60,
  requires_appointment: true,
  vat_type_id: null,
  treatment_scope: 'tooth',
  is_diagnostic: false,
  requires_surfaces: false,
  is_active: true,
  sessions: [],
  odontogram_mapping: {
    id: 'm1',
    odontogram_treatment_type: 'root_canal_full',
    clinical_category: 'endodoncia',
    visualization_rules: [],
    visualization_config: {}
  }
}

async function open(item: typeof rootCanal | null) {
  const wrapper = await mountSuspended(CatalogItemModal, { props: { open: true, item, categories, loading: false } })
  await flushPromises()
  return { wrapper, vm: wrapper.vm as unknown as ModalVm }
}

describe('CatalogItemModal odontogram mapping (#1463)', () => {
  it('"No odontogram mapping" on an edit sends odontogram_mapping: null', async () => {
    const { wrapper, vm } = await open(rootCanal)
    expect(vm.odontogramType).toBe('root_canal_full')
    vm.odontogramType = undefined
    await flushPromises()
    vm.handleSubmit()
    const saved = wrapper.emitted('save') as Record<string, unknown>[][]
    expect(saved[0]![0]!).toHaveProperty('odontogram_mapping', null)
  })

  it('an untouched mapping is sent back as it was', async () => {
    const { wrapper, vm } = await open(rootCanal)
    vm.handleSubmit()
    const saved = wrapper.emitted('save') as Record<string, unknown>[][]
    expect(saved[0]![0]!.odontogram_mapping).toEqual({
      odontogram_treatment_type: 'root_canal_full',
      clinical_category: 'endodoncia'
    })
  })
})
