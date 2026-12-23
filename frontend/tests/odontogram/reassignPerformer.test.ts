import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import TreatmentEditModal from '#module-layers/odontogram/frontend/components/odontogram/TreatmentEditModal.vue'
import ReassignPerformerPage from '#module-layers/odontogram/frontend/pages/odontogram/reassign-performer.vue'
import { PERMISSIONS } from '~~/app/config/permissions'
import type { PerformedTreatmentRow, ToothTreatmentView } from '~~/app/types'

const { get, post, patch, granted, fetchPerformedTreatments, bulkReassignPerformer } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  granted: { value: new Set<string>() },
  fetchPerformedTreatments: vi.fn(),
  bulkReassignPerformer: vi.fn()
}))

mockNuxtImport('useApi', () => () => ({ get, post, put: vi.fn(), patch, del: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))
// `useTreatments` lives in a module layer, which CI does not auto-import
// (no /module_layers mount), so register it as a global like the other tests.
vi.stubGlobal('useTreatments', () => ({
  fetchPerformedTreatments,
  bulkReassignPerformer
}))

const PROF_1 = '11111111-1111-4111-8111-111111111111'
const PROF_2 = '22222222-2222-4222-8222-222222222222'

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

const sampleRows: PerformedTreatmentRow[] = [
  {
    earned_entry_id: 'e1',
    treatment_id: 't1',
    source_session_id: 's1',
    patient_id: 'p1',
    patient_name: 'Lucía Ejemplo',
    treatment_name: 'Ortodoncia mensual',
    clinical_type: 'other',
    session_description: 'Mensualidad 1',
    performed_at: '2026-06-10T10:00:00Z',
    performed_by: null,
    performed_by_name: null,
    performed_by_is_professional: false,
    suggested_professional_id: PROF_2,
    suggested_professional_name: 'Dr. Diego Prueba'
  },
  {
    earned_entry_id: 'e2',
    treatment_id: 't1',
    source_session_id: 's2',
    patient_id: 'p1',
    patient_name: 'Lucía Ejemplo',
    treatment_name: 'Ortodoncia mensual',
    clinical_type: 'other',
    session_description: 'Mensualidad 2',
    performed_at: '2026-07-10T10:00:00Z',
    performed_by: PROF_1,
    performed_by_name: 'Dra. Clara Demo',
    performed_by_is_professional: true,
    suggested_professional_id: null,
    suggested_professional_name: null
  }
]

beforeEach(() => {
  granted.value = new Set()
  get.mockReset()
  post.mockReset()
  patch.mockReset()
  fetchPerformedTreatments.mockReset()
  bulkReassignPerformer.mockReset()

  get.mockResolvedValue({
    data: [
      { id: PROF_1, first_name: 'Clara', last_name: 'Demo' },
      { id: PROF_2, first_name: 'Diego', last_name: 'Prueba' }
    ]
  })
  fetchPerformedTreatments.mockResolvedValue({
    data: sampleRows,
    total: sampleRows.length,
    page: 1,
    page_size: 50
  })
  bulkReassignPerformer.mockResolvedValue({
    batch_id: 'b1',
    updated_count: 1,
    skipped_count: 0,
    total: 1
  })
})

describe('BP2a · Reassign performer UI (#1818)', () => {
  it('hides the change-professional button in TreatmentEditModal without permission', async () => {
    const wrapper = await mountSuspended(TreatmentEditModal, {
      props: { treatment: sampleTreatment, open: true },
      global: { stubs: { UModal: { template: '<div><slot name="content" /></div>' } } }
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="change-performer-btn"]').exists()).toBe(false)
  })

  it('shows the change-professional button in TreatmentEditModal with clinical.performer.reassign', async () => {
    granted.value = new Set([PERMISSIONS.clinical.performerReassign])
    const wrapper = await mountSuspended(TreatmentEditModal, {
      props: { treatment: sampleTreatment, open: true },
      global: { stubs: { UModal: { template: '<div><slot name="content" /></div>' } } }
    })
    await flushPromises()
    expect(wrapper.find('[data-testid="change-performer-btn"]').exists()).toBe(true)
  })

  it('blocks the bulk screen when user lacks clinical.performer.reassign', async () => {
    const wrapper = await mountSuspended(ReassignPerformerPage)
    await flushPromises()
    expect(wrapper.find('[data-testid="no-permission-alert"]').exists()).toBe(true)
    expect(fetchPerformedTreatments).not.toHaveBeenCalled()
  })

  it('never auto-assigns and applies suggestions only to checked rows with a suggestion', async () => {
    granted.value = new Set([PERMISSIONS.clinical.performerReassign])
    const wrapper = await mountSuspended(ReassignPerformerPage, {
      global: {
        stubs: {
          UModal: {
            props: ['open'],
            template: '<div v-if="open"><slot name="content" /></div>'
          }
        }
      }
    })
    await flushPromises()

    // Nothing auto-assigned on load.
    expect(bulkReassignPerformer).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="apply-suggestions-btn"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="assign-manual-btn"]').attributes('disabled')).toBeDefined()

    // Select both rows (e1 has suggestion PROF_2; e2 has NO suggestion).
    const checkboxes = wrapper.findAll('tbody input[type="checkbox"]')
    expect(checkboxes.length).toBe(2)
    await checkboxes[0]!.trigger('change')
    await checkboxes[1]!.trigger('change')
    await flushPromises()

    // Apply suggestions -> opens confirmation modal -> confirm sends ONLY e1 (s1) to PROF_2.
    await wrapper.find('[data-testid="apply-suggestions-btn"]').trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="confirm-bulk-reassign-btn"]').trigger('click')
    await flushPromises()

    expect(bulkReassignPerformer).toHaveBeenCalledTimes(1)
    expect(bulkReassignPerformer).toHaveBeenCalledWith(
      [{ treatment_id: 't1', source_session_id: 's1' }],
      PROF_2
    )
  })
})
