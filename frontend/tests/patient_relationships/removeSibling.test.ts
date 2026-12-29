import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import PatientRelationshipsCard from '../../../backend/app/modules/patient_relationships/frontend/components/summary/PatientRelationshipsCard.vue'

const apiGet = vi.fn()
const apiDel = vi.fn()

mockNuxtImport('useApi', () => () => ({ get: apiGet, del: apiDel, post: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useDataBus', () => () => ({ on: vi.fn(), publish: vi.fn() }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params?: Record<string, unknown>) => (params ? `${key}:${JSON.stringify(params)}` : key)
}))

const rel = (id: string, other: string, name: string, type = 'sibling') => ({
  id, patient_id: 'x', related_patient_id: other, related_patient_name: name, relationship_type: type, created_at: ''
})

// Mateo is linked to the mother (by mistake) and to Sofía; the mother is linked to both children.
const lists: Record<string, unknown[]> = {
  mateo: [rel('m-mother', 'mother', 'Lucía Vega'), rel('m-sofia', 'sofia', 'Sofía Vega')],
  mother: [rel('mo-mateo', 'mateo', 'Mateo Vega'), rel('mo-sofia', 'sofia', 'Sofía Vega')]
}

async function mountCard() {
  const wrapper = await mountSuspended(PatientRelationshipsCard, {
    props: { ctx: { patient: { id: 'mateo', first_name: 'Mateo', last_name: 'Vega' } } } as never,
    global: {
      stubs: {
        SummaryCard: { template: '<div><slot name="header-trailing" /><slot /></div>' },
        UModal: { props: ['open'], template: '<div v-if="open" data-test="modal"><slot name="body" /><slot name="footer" /></div>' }
      }
    }
  })
  await flushPromises()
  await wrapper.find('button[aria-label="common.edit"]').trigger('click')
  await flushPromises()
  return wrapper
}

describe('removing a sibling link', () => {
  beforeEach(() => {
    apiGet.mockReset()
    apiDel.mockReset()
    apiDel.mockResolvedValue(undefined)
    apiGet.mockImplementation(async (url: string) => {
      const id = /patients\/([^/]+)\/relationships/.exec(url)?.[1] ?? ''
      return { data: lists[id] ?? [] }
    })
  })
  afterEach(() => vi.clearAllMocks())

  it('asks before touching the other siblings and removes only this link by default', async () => {
    const wrapper = await mountCard()
    await wrapper.findAll('button[aria-label="common.remove"]')[0]!.trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-test="modal"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Sofía Vega')
    expect(apiDel).not.toHaveBeenCalled()

    await wrapper.find('[data-test="remove-only-this"]').trigger('click')
    await flushPromises()
    expect(apiDel).toHaveBeenCalledTimes(1)
    expect(apiDel.mock.calls[0]![0]).toBe('/api/v1/patient_relationships/patients/mateo/relationships/m-mother')
  })

  it('removes the same person from the other siblings too, and nothing else, when asked', async () => {
    const wrapper = await mountCard()
    await wrapper.findAll('button[aria-label="common.remove"]')[0]!.trigger('click')
    await flushPromises()
    await wrapper.find('[data-test="remove-also-others"]').trigger('click')
    await flushPromises()

    const urls = apiDel.mock.calls.map(c => c[0])
    expect(urls).toContain('/api/v1/patient_relationships/patients/mother/relationships/mo-sofia')
    expect(urls).toContain('/api/v1/patient_relationships/patients/mateo/relationships/m-mother')
    expect(urls).not.toContain('/api/v1/patient_relationships/patients/mother/relationships/mo-mateo')
    expect(urls).toHaveLength(2)
  })

  it('removes straight away when the person has no other sibling in common', async () => {
    lists.mother = [rel('mo-mateo', 'mateo', 'Mateo Vega')]
    const wrapper = await mountCard()
    await wrapper.findAll('button[aria-label="common.remove"]')[0]!.trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-test="modal"]').exists()).toBe(false)
    expect(apiDel).toHaveBeenCalledTimes(1)
    lists.mother = [rel('mo-mateo', 'mateo', 'Mateo Vega'), rel('mo-sofia', 'sofia', 'Sofía Vega')]
  })
})
