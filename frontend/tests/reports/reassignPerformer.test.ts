import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import ReassignPerformerPage from '#module-layers/reports/frontend/pages/reports/reassign-performer.vue'
import { PERMISSIONS } from '~~/app/config/permissions'
import type { PerformedTreatmentRow } from '#module-layers/reports/frontend/composables/usePerformerReassignment'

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
vi.mock('#module-layers/reports/frontend/composables/usePerformerReassignment', () => ({
  usePerformerReassignment: () => ({ fetchPerformedTreatments, bulkReassignPerformer })
}))

const PROF_1 = '11111111-1111-4111-8111-111111111111'
const PROF_2 = '22222222-2222-4222-8222-222222222222'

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

describe('Reassign performer UI (#1818)', () => {
  it('blocks the bulk screen when user lacks reports.production.reassign_performer', async () => {
    const wrapper = await mountSuspended(ReassignPerformerPage)
    await flushPromises()
    expect(wrapper.find('[data-testid="no-permission-alert"]').exists()).toBe(true)
    expect(fetchPerformedTreatments).not.toHaveBeenCalled()
  })

  it('sends suggestions for different professionals in one request', async () => {
    granted.value = new Set([PERMISSIONS.reports.productionReassignPerformer])
    fetchPerformedTreatments.mockResolvedValue({
      data: [sampleRows[0], { ...sampleRows[1], suggested_professional_id: PROF_1 }],
      total: 2, page: 1, page_size: 50
    })
    const wrapper = await mountSuspended(ReassignPerformerPage, {
      global: { stubs: { UModal: { props: ['open'], template: '<div v-if="open"><slot name="content" /></div>' } } }
    })
    await flushPromises()
    for (const checkbox of wrapper.findAll('tbody input[type="checkbox"]')) {
      await checkbox.trigger('change')
    }
    await wrapper.find('[data-testid="apply-suggestions-btn"]').trigger('click')
    await wrapper.find('[data-testid="confirm-bulk-reassign-btn"]').trigger('click')
    await flushPromises()
    expect(bulkReassignPerformer).toHaveBeenCalledTimes(1)
    expect(bulkReassignPerformer).toHaveBeenCalledWith([
      { treatment_id: 't1', source_session_id: 's1', performed_by: PROF_2 },
      { treatment_id: 't1', source_session_id: 's2', performed_by: PROF_1 }
    ])
  })

  it('never auto-assigns and applies suggestions only to checked rows with a suggestion', async () => {
    granted.value = new Set([PERMISSIONS.reports.productionReassignPerformer])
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
      [{ treatment_id: 't1', source_session_id: 's1', performed_by: PROF_2 }]
    )
  })
})
