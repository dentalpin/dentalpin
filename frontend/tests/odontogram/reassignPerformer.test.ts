import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import TreatmentEditModal from '#module-layers/odontogram/frontend/components/odontogram/TreatmentEditModal.vue'
import { PERMISSIONS } from '~~/app/config/permissions'
import type { ToothTreatmentView } from '~~/app/types'

const { get, post, patch, granted } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  granted: { value: new Set<string>() }
}))

mockNuxtImport('useApi', () => () => ({ get, post, put: vi.fn(), patch, del: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))
const PROF_2 = '22222222-2222-4222-8222-222222222222'
const PROF_1 = '11111111-1111-4111-8111-111111111111'

const sampleTreatment: ToothTreatmentView = {
  id: 'aaaa1111-1111-4111-8111-111111111111',
  treatment_id: 'aaaa1111-1111-4111-8111-111111111111',
  tooth_number: 16,
  treatment_type: 'crown',
  status: 'existing',
  surfaces: null,
  notes: null,
  recorded_at: '2026-06-10T10:00:00Z',
  performed_at: '2026-06-10T10:00:00Z',
  performed_by: PROF_1,
  performed_by_name: 'Dra. Clara Demo',
  catalog_item: { id: 'c1', internal_code: 'COR', names: { es: 'Corona', en: 'Crown' } }
}

beforeEach(() => {
  granted.value = new Set()
  get.mockReset()
  post.mockReset()
  patch.mockReset()
  get.mockResolvedValue({
    data: [
      { id: PROF_1, first_name: 'Clara', last_name: 'Demo' },
      { id: PROF_2, first_name: 'Diego', last_name: 'Prueba' }
    ]
  })
})

describe('Reassign performer UI (#1818)', () => {
  it('hides the change-professional button in TreatmentEditModal without permission', async () => {
    const wrapper = await mountSuspended(TreatmentEditModal, {
      props: { treatment: sampleTreatment, open: true },
      global: { stubs: { UModal: { template: '<div><slot name="content" /></div>' } } }
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="change-performer-btn"]').exists()).toBe(false)
  })

  it('shows the change-professional button in TreatmentEditModal with odontogram.treatments.reassign_performer', async () => {
    granted.value = new Set([PERMISSIONS.odontogram.treatmentsReassignPerformer])
    const wrapper = await mountSuspended(TreatmentEditModal, {
      props: { treatment: sampleTreatment, open: true },
      global: { stubs: { UModal: { template: '<div><slot name="content" /></div>' } } }
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="change-performer-btn"]').exists()).toBe(true)
  })
})
