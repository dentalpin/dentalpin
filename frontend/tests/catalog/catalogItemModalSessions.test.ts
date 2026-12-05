import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { computed } from 'vue'
import { afterAll, describe, expect, it, vi } from 'vitest'
import CatalogItemModal from '../../module_layers/catalog/frontend/components/catalog/CatalogItemModal.vue'

// #1464: saving a treatment rebuilt every session as `{ [locale]: label }`
// and the server replaces the whole template, so one edit (even of the
// price only) deleted the session names in every other language.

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

interface SessionPayload { sequence: number, labels: Record<string, string>, default_price: number }
interface ModalVm {
  locale: string
  formData: { default_price?: number }
  sessions: { label: string, default_price: number }[]
  addSession: () => void
  removeSession: (idx: number) => void
  handleSubmit: () => void
}

const categories = [{ id: 'cat1', key: 'prosthetics', names: { es: 'Prótesis', en: 'Prosthetics' } }]
const impressions = { es: 'Toma de medidas', en: 'Impressions', fr: 'Empreintes' }
const placement = { es: 'Colocación', en: 'Placement', fr: 'Pose' }

function crown(sessions: { sequence: number, labels: Record<string, string>, default_price: number }[]) {
  return {
    id: 'crown',
    internal_code: 'REST-CROWN-MC',
    category_id: 'cat1',
    names: { es: 'Corona', en: 'Crown' },
    default_price: 400,
    cost_price: 0,
    pricing_strategy: 'flat',
    default_duration_minutes: 60,
    requires_appointment: true,
    vat_type_id: null,
    treatment_scope: 'tooth',
    is_diagnostic: false,
    requires_surfaces: false,
    is_active: true,
    sessions: sessions.map((s, i) => ({ id: `s${i}`, ...s }))
  }
}

const twoSessions = crown([
  { sequence: 1, labels: impressions, default_price: 150 },
  { sequence: 2, labels: placement, default_price: 250 }
])

async function open(item: ReturnType<typeof crown>) {
  const wrapper = await mountSuspended(CatalogItemModal, { props: { open: true, item, categories, loading: false } })
  await flushPromises()
  return { wrapper, vm: wrapper.vm as unknown as ModalVm }
}

function savedSessions(wrapper: Awaited<ReturnType<typeof mountSuspended>>): SessionPayload[] {
  const saved = wrapper.emitted('save') as { sessions: SessionPayload[] }[][]
  return saved[0]![0]!.sessions
}

describe('CatalogItemModal session labels (#1464)', () => {
  it('a price-only edit keeps the session names in every language', async () => {
    const { wrapper, vm } = await open(twoSessions)
    vm.formData.default_price = 450
    vm.sessions[1]!.default_price = 300
    vm.handleSubmit()
    expect(savedSessions(wrapper).map(s => s.labels)).toEqual([impressions, placement])
  })

  it('renaming a session changes only the current language', async () => {
    const { wrapper, vm } = await open(twoSessions)
    vm.sessions[0]!.label = 'Renamed'
    vm.handleSubmit()
    const [first, second] = savedSessions(wrapper)
    expect(first!.labels).toEqual({ ...impressions, [vm.locale]: 'Renamed' })
    expect(second!.labels).toEqual(placement)
  })

  it('removing a session does not shift its names onto the next one; a new one gets only the current language', async () => {
    const { wrapper, vm } = await open(twoSessions)
    vm.removeSession(0)
    vm.addSession()
    vm.sessions[1]!.label = 'Check-up'
    vm.sessions[1]!.default_price = 150
    vm.handleSubmit()
    expect(savedSessions(wrapper)).toEqual([
      { sequence: 1, labels: placement, default_price: 250 },
      { sequence: 2, labels: { [vm.locale]: 'Check-up' }, default_price: 150 }
    ])
  })

  it('an untouched name shown through the fallback is not stored under the current language', async () => {
    const { wrapper, vm } = await open(crown([{ sequence: 1, labels: { xx: 'Other', es: 'Única' }, default_price: 400 }]))
    expect(vm.sessions[0]!.label).toBe('Única')
    vm.handleSubmit()
    expect(savedSessions(wrapper)[0]!.labels).toEqual({ xx: 'Other', es: 'Única' })
  })
})
