import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import TreatmentBar from '#module-layers/odontogram/frontend/components/odontogram/TreatmentBar.vue'
import { useTreatmentCatalog } from '#module-layers/catalog/frontend/composables/useTreatmentCatalog'

// #1555: the bar fetched /catalog/odontogram-treatments only while the
// session-wide `treatmentCatalog:initialized` flag was false, so a treatment
// created, renamed or deleted in Settings > Catalog never reached it until a
// full page reload.

const { get, server } = vi.hoisted(() => ({ get: vi.fn(), server: { items: [] as unknown[] } }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))

// CI's frontend-test registers no module layers: provide the layer composables
// TreatmentBar auto-imports (the real catalog one, fakes for the rest).
vi.stubGlobal('useTreatmentCatalog', useTreatmentCatalog)
vi.stubGlobal('useTreatments', () => ({ createGlobalTreatment: vi.fn() }))
vi.stubGlobal('useTreatmentPlans', () => ({}))
vi.stubGlobal('usePerformedToast', () => ({ show: vi.fn() }))

const composite = {
  id: '11111111-1111-4111-8111-111111111111',
  internal_code: 'OBT-NEW',
  names: { en: 'Brand new composite', es: 'Composite nuevo' },
  default_price: '90.00',
  treatment_scope: 'tooth',
  requires_surfaces: true,
  is_diagnostic: false,
  pricing_strategy: 'flat',
  odontogram_treatment_type: 'filling_composite',
  visualization_rules: [],
  visualization_config: {},
  clinical_category: 'restauradora',
  category_key: 'restorative',
  category_names: { en: 'Restorative' }
}

const props = { selectedStatus: 'planned' as const, mode: 'planning' as const }

describe('TreatmentBar catalog refresh (#1555)', () => {
  it('shows catalog changes made after the first visit, without a reload', async () => {
    get.mockImplementation(() => Promise.resolve({ data: server.items }))

    server.items = [] // catalog not seeded yet -> hard-coded fallback
    const first = await mountSuspended(TreatmentBar, { props })
    await flushPromises()
    expect(first.text()).not.toContain('Brand new composite')
    first.unmount()

    server.items = [composite] // created in Settings > Catalog
    const second = await mountSuspended(TreatmentBar, { props })
    await flushPromises()
    expect(second.text()).toContain('Brand new composite')
    second.unmount()

    server.items = [{ ...composite, names: { en: 'Renamed composite', es: 'Composite renombrado' } }]
    const third = await mountSuspended(TreatmentBar, { props })
    await flushPromises()
    expect(third.text()).toContain('Renamed composite')
    expect(third.text()).not.toContain('Brand new composite')
    third.unmount()
  })
})
