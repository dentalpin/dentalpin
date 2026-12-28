import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { computed } from 'vue'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import CatalogItemModal from '../../module_layers/catalog/frontend/components/catalog/CatalogItemModal.vue'

// #1938: the name field read `names[locale]` with no fallback. The seed ships
// names in es/en/fr/hi/ta/te only, so in German (and every other UI
// language) an existing treatment opened with an empty name, the form was
// invalid and Save did nothing.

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
afterEach(async () => {
  await useNuxtApp().$i18n.setLocale('en')
})

interface ModalVm {
  itemName: string
  isValid: boolean
  formData: { default_price?: number }
  handleSubmit: () => void
}

const categories = [{ id: 'cat1', key: 'endodontics', names: { es: 'Endodoncia', en: 'Endodontics' } }]
// The languages seed.py ships names in.
const seededNames = { es: 'Endodoncia unirradicular', en: 'Single-root canal', fr: 'Endodontie', hi: 'h', ta: 't', te: 'e' }
const item = {
  id: 'rc',
  internal_code: 'ENDO-1',
  category_id: 'cat1',
  is_system: true,
  names: seededNames,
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
  odontogram_mapping: null
}

async function openIn(locale: string, props: Record<string, unknown> = { item }) {
  await useNuxtApp().$i18n.setLocale(locale)
  // A system item renders a tooltip that needs a TooltipProvider the test
  // app does not mount.
  const wrapper = await mountSuspended(CatalogItemModal, {
    props: { open: true, categories, loading: false, ...props },
    global: { stubs: { UTooltip: { template: '<div><slot /></div>' } } }
  })
  await flushPromises()
  return { wrapper, vm: wrapper.vm as unknown as ModalVm }
}

function saved(wrapper: Awaited<ReturnType<typeof mountSuspended>>, event = 'save') {
  const calls = wrapper.emitted(event) as { names: Record<string, string> }[][] | undefined
  return calls?.[0]?.[0]
}

describe('CatalogItemModal name in a language the item has no name in (#1938)', () => {
  it('shows the es fallback and an untouched save keeps the names as they are', async () => {
    const { wrapper, vm } = await openIn('de')
    expect(vm.itemName).toBe('Endodoncia unirradicular')
    expect(vm.isValid).toBe(true)
    vm.formData.default_price = 250
    vm.handleSubmit()
    expect(saved(wrapper)?.names).toEqual(seededNames)
  })

  it('an edited name is stored under the current language only', async () => {
    const { wrapper, vm } = await openIn('de')
    vm.itemName = 'Wurzelbehandlung'
    vm.handleSubmit()
    expect(saved(wrapper)?.names).toEqual({ ...seededNames, de: 'Wurzelbehandlung' })
  })

  it('a name in the current language is shown and edited in place', async () => {
    const { wrapper, vm } = await openIn('en')
    expect(vm.itemName).toBe('Single-root canal')
    vm.itemName = 'Root canal, one root'
    vm.handleSubmit()
    expect(saved(wrapper)?.names).toEqual({ ...seededNames, en: 'Root canal, one root' })
  })

  it('a new treatment starts with an empty name and stores it under the current language', async () => {
    const { wrapper, vm } = await openIn('de', { item: null })
    expect(vm.itemName).toBe('')
    expect(vm.isValid).toBe(false)
    vm.itemName = 'Neue Behandlung'
    ;(vm.formData as Record<string, unknown>).internal_code = 'NEW-1'
    vm.handleSubmit()
    expect(saved(wrapper, 'create')?.names).toEqual({ de: 'Neue Behandlung' })
  })
})
