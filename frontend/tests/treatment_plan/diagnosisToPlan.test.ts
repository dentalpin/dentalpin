import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import type { OdontogramTreatment, Treatment } from '../../app/types'
import { useDiagnosisToPlan } from '#module-layers/treatment_plan/frontend/composables/useDiagnosisToPlan'
import UncoveredDiagnosesStrip from '#module-layers/treatment_plan/frontend/components/clinical/UncoveredDiagnosesStrip.vue'
import TreatmentPlanModal from '#module-layers/treatment_plan/frontend/components/treatment-plans/TreatmentPlanModal.vue'

const granted = vi.hoisted(() => ({ value: new Set<string>() }))
const mockTreatments = vi.hoisted(() => ({ value: [] as Treatment[] }))
const mockCatalog = vi.hoisted(() => ({ value: [] as OdontogramTreatment[] }))
const mockPlans = vi.hoisted(() => ({ value: [] as Array<{ id: string, title?: string | null, plan_number?: string, status: string }> }))
const mockCreateTreatment = vi.hoisted(() => vi.fn())
const mockDeleteTreatment = vi.hoisted(() => vi.fn())
const mockAddItem = vi.hoisted(() => vi.fn())
const mockCreatePlan = vi.hoisted(() => vi.fn())
const mockUpdatePlan = vi.hoisted(() => vi.fn())
const mockFetchTreatments = vi.hoisted(() => vi.fn(async () => {}))
const mockFetchPlans = vi.hoisted(() => vi.fn(async () => {}))

mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (...ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))
const mockTranslate = vi.hoisted(() => vi.fn((key: string) => key))
mockNuxtImport('useI18n', () => () => ({
  t: mockTranslate,
  locale: ref('en')
}))
mockNuxtImport('useToast', () => () => ({
  add: vi.fn()
}))
mockNuxtImport('useAuth', () => () => ({
  user: ref({ id: 'prof-1' })
}))
mockNuxtImport('useProfessionals', () => () => ({
  professionals: ref([]),
  fetchProfessionals: vi.fn(async () => {}),
  getProfessionalFullName: vi.fn(() => ''),
  getProfessionalById: vi.fn(() => undefined)
}))

vi.stubGlobal('useTreatments', () => ({
  treatments: mockTreatments,
  fetchTreatments: mockFetchTreatments,
  createTreatment: mockCreateTreatment,
  deleteTreatment: mockDeleteTreatment
}))
vi.stubGlobal('useTreatmentCatalog', () => ({
  treatments: mockCatalog,
  initialized: ref(true),
  fetchTreatments: vi.fn(async () => {})
}))
vi.stubGlobal('useTreatmentPlans', () => ({
  plans: mockPlans,
  loading: ref(false),
  fetchPlans: mockFetchPlans,
  createPlan: mockCreatePlan,
  updatePlan: mockUpdatePlan,
  addItem: mockAddItem
}))
vi.stubGlobal('useDiagnosisToPlan', useDiagnosisToPlan)

afterAll(() => vi.unstubAllGlobals())
afterEach(() => {
  granted.value = new Set()
  mockTreatments.value = []
  mockCatalog.value = []
  mockPlans.value = []
  vi.clearAllMocks()
})

function makeTreatment(overrides: Partial<Treatment> & { id: string, clinical_type: string }): Treatment {
  return {
    clinic_id: 'clinic-1',
    patient_id: 'patient-1',
    scope: 'tooth',
    status: 'existing',
    recorded_at: '2026-12-20T10:00:00Z',
    source_module: 'odontogram',
    teeth: [{ tooth_number: 16, surfaces: ['M', 'O'] }],
    ...overrides
  } as Treatment
}

describe('useDiagnosisToPlan (#1777)', () => {
  it('deletes the newly created planned treatment and counts it as failed if addItem returns null', async () => {
    mockCreateTreatment.mockResolvedValue({ id: 'orphan-tx-1' })
    mockAddItem.mockResolvedValue(null)
    mockDeleteTreatment.mockResolvedValue(true)

    const { planDiagnosisBatch } = useDiagnosisToPlan()
    const result = await planDiagnosisBatch('patient-1', 'plan-1', [
      {
        entry: { toothNumber: 16, surfaces: ['M', 'O'] },
        option: {
          value: 'filling_composite',
          label: 'Composite filling',
          clinicalType: 'filling_composite',
          catalogItemId: null,
          suggested: true
        }
      }
    ])

    expect(mockCreateTreatment).toHaveBeenCalledTimes(1)
    expect(mockAddItem).toHaveBeenCalledWith('plan-1', { treatment_id: 'orphan-tx-1' })
    expect(mockDeleteTreatment).toHaveBeenCalledWith('orphan-tx-1')
    expect(result).toEqual({ added: 0, failed: 1 })
  })

  it('deletes the newly created planned treatment and counts it as failed if addItem throws', async () => {
    mockCreateTreatment.mockResolvedValue({ id: 'orphan-tx-2' })
    mockAddItem.mockRejectedValue(new Error('Network error'))
    mockDeleteTreatment.mockResolvedValue(true)

    const { planDiagnosisBatch } = useDiagnosisToPlan()
    const result = await planDiagnosisBatch('patient-1', 'plan-1', [
      {
        entry: { toothNumber: 26, surfaces: [] },
        option: {
          value: 'root_canal_full',
          label: 'Root canal',
          clinicalType: 'root_canal_full',
          catalogItemId: null,
          suggested: true
        }
      }
    ])

    expect(mockDeleteTreatment).toHaveBeenCalledWith('orphan-tx-2')
    expect(result).toEqual({ added: 0, failed: 1 })
  })
})

describe('UncoveredDiagnosesStrip (#1777)', () => {
  it('lists uncovered diagnoses, emits tooth-hover, and adds a planned item inheriting tooth & surfaces', async () => {
    mockTreatments.value = [
      makeTreatment({ id: 'diag-1', clinical_type: 'caries', teeth: [{ tooth_number: 16, surfaces: ['M', 'O'] }] })
    ]
    mockCreateTreatment.mockResolvedValue({ id: 'planned-1' })
    mockAddItem.mockResolvedValue({ id: 'item-1', treatment_id: 'planned-1' })

    const wrapper = await mountSuspended(UncoveredDiagnosesStrip, {
      props: {
        patientId: 'patient-1',
        planId: 'plan-1',
        planItems: []
      }
    })
    await flushPromises()

    const rows = wrapper.findAll('[data-testid="uncovered-diagnosis-row"]')
    expect(rows).toHaveLength(1)
    expect(rows[0].text()).toContain('16')
    expect(rows[0].text()).toContain('(M, O)')

    await rows[0].trigger('mouseenter')
    expect(wrapper.emitted('tooth-hover')?.[0]).toEqual([16])

    await wrapper.find('[data-testid="uncovered-diagnosis-add-btn"]').trigger('click')
    await flushPromises()

    expect(mockCreateTreatment).toHaveBeenCalledWith('patient-1', expect.objectContaining({
      clinical_type: 'filling_composite',
      tooth_numbers: [16],
      surfaces: ['M', 'O'],
      status: 'planned'
    }))
    expect(mockAddItem).toHaveBeenCalledWith('plan-1', { treatment_id: 'planned-1' })
    expect(wrapper.emitted('added')).toHaveLength(1)
  })

  it('preselects molar endodontics for pulpitis on tooth 36 in the strip', async () => {
    mockCatalog.value = [
      {
        id: '11111111-1111-1111-1111-111111111101',
        internal_code: 'ENDO-UNI',
        names: { en: 'Single-root endodontics' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full'
      },
      {
        id: '11111111-1111-1111-1111-111111111103',
        internal_code: 'ENDO-MULTI',
        names: { en: 'Molar endodontics' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full'
      }
    ] as unknown as OdontogramTreatment[]
    mockTreatments.value = [
      makeTreatment({ id: 'diag-36', clinical_type: 'pulpitis', teeth: [{ tooth_number: 36, surfaces: [] }] })
    ]
    mockCreateTreatment.mockResolvedValue({ id: 'planned-36' })
    mockAddItem.mockResolvedValue({ id: 'item-36', treatment_id: 'planned-36' })

    const wrapper = await mountSuspended(UncoveredDiagnosesStrip, {
      props: {
        patientId: 'patient-1',
        planId: 'plan-1',
        planItems: []
      }
    })
    await flushPromises()

    await wrapper.find('[data-testid="uncovered-diagnosis-add-btn"]').trigger('click')
    await flushPromises()

    expect(mockCreateTreatment).toHaveBeenCalledWith('patient-1', expect.objectContaining({
      clinical_type: 'root_canal_full',
      catalog_item_id: '11111111-1111-1111-1111-111111111103',
      tooth_numbers: [36],
      status: 'planned'
    }))
  })

  it('disables every row add button while one diagnosis is being added', async () => {
    mockTreatments.value = [
      makeTreatment({ id: 'diag-1', clinical_type: 'caries', teeth: [{ tooth_number: 16, surfaces: ['O'] }] }),
      makeTreatment({ id: 'diag-2', clinical_type: 'caries', teeth: [{ tooth_number: 26, surfaces: ['M'] }] })
    ]
    let resolveCreate!: (value: { id: string }) => void
    mockCreateTreatment.mockImplementation(() => new Promise((resolve) => {
      resolveCreate = resolve
    }))
    mockAddItem.mockResolvedValue({ id: 'item-1', treatment_id: 'planned-1' })

    const wrapper = await mountSuspended(UncoveredDiagnosesStrip, {
      props: {
        patientId: 'patient-1',
        planId: 'plan-1',
        planItems: []
      }
    })
    await flushPromises()

    const buttons = () => wrapper.findAll('[data-testid="uncovered-diagnosis-add-btn"]')
    expect(buttons()).toHaveLength(2)
    expect(buttons().every(b => b.attributes('disabled') === undefined)).toBe(true)

    await buttons()[0]!.trigger('click')
    await flushPromises()

    // While the first row is in flight, every row button is disabled and ignores clicks.
    expect(buttons()[0]!.attributes('disabled')).toBeDefined()
    expect(buttons()[1]!.attributes('disabled')).toBeDefined()
    await buttons()[1]!.trigger('click')
    expect(mockCreateTreatment).toHaveBeenCalledTimes(1)

    resolveCreate({ id: 'planned-1' })
    await flushPromises()

    expect(buttons().every(b => b.attributes('disabled') === undefined)).toBe(true)
  })
})

describe('TreatmentPlanModal diagnosis checklist (#1777)', () => {
  const modalStubs = {
    UModal: {
      props: ['open'],
      template: '<div v-if="open"><slot name="content" /></div>'
    },
    UCard: {
      template: '<div><slot name="header" /><slot /><slot name="footer" /></div>'
    }
  }

  it('hides the "Include from diagnosis" list when the patient has no uncovered diagnoses', async () => {
    granted.value = new Set(['treatment_plan.plans.write', 'odontogram.treatments.write'])
    mockTreatments.value = [
      // Already covered by a planned filling on the same tooth & surface
      makeTreatment({ id: 'diag-covered', clinical_type: 'caries', teeth: [{ tooth_number: 16, surfaces: ['O'] }] }),
      makeTreatment({ id: 'plan-1', clinical_type: 'filling_composite', status: 'planned', teeth: [{ tooth_number: 16, surfaces: ['O'] }] })
    ]

    const wrapper = await mountSuspended(TreatmentPlanModal, {
      props: {
        modelValue: false,
        patientId: 'patient-1'
      },
      global: { stubs: modalStubs }
    })

    await wrapper.setProps({ modelValue: true })
    await flushPromises()

    expect(wrapper.find('[data-testid="modal-diagnosis-import"]').exists()).toBe(false)
  })

  it('shows the "Include from diagnosis" list when the patient has uncovered diagnoses', async () => {
    granted.value = new Set(['treatment_plan.plans.write', 'odontogram.treatments.write'])
    mockTreatments.value = [
      makeTreatment({ id: 'diag-open', clinical_type: 'pulpitis', teeth: [{ tooth_number: 36, surfaces: [] }] })
    ]

    const wrapper = await mountSuspended(TreatmentPlanModal, {
      props: {
        modelValue: false,
        patientId: 'patient-1'
      },
      global: { stubs: modalStubs }
    })

    await wrapper.setProps({ modelValue: true })
    await flushPromises()

    const checklist = wrapper.find('[data-testid="modal-diagnosis-import"]')
    expect(checklist.exists()).toBe(true)
    expect(checklist.text()).toContain('36')
  })

  it('leaves pulpitis unchecked when custom catalog has multiple tied root_canal_full items without seed codes', async () => {
    granted.value = new Set(['treatment_plan.plans.write', 'odontogram.treatments.write'])
    mockCatalog.value = [
      {
        id: '22222222-2222-2222-2222-222222222201',
        internal_code: 'CUSTOM-RC-1',
        names: { en: 'Custom root canal A' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full'
      },
      {
        id: '22222222-2222-2222-2222-222222222202',
        internal_code: 'CUSTOM-RC-2',
        names: { en: 'Custom root canal B' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full'
      }
    ] as unknown as OdontogramTreatment[]
    mockTreatments.value = [
      makeTreatment({ id: 'diag-36', clinical_type: 'pulpitis', teeth: [{ tooth_number: 36, surfaces: [] }] })
    ]

    const wrapper = await mountSuspended(TreatmentPlanModal, {
      props: {
        modelValue: false,
        patientId: 'patient-1'
      },
      global: { stubs: modalStubs }
    })

    await wrapper.setProps({ modelValue: true })
    await flushPromises()

    const checklist = wrapper.find('[data-testid="modal-diagnosis-import"]')
    expect(checklist.exists()).toBe(true)
    // With 0 rows pre-checked, the footer shows the plain create button instead of createWithCount
    expect(wrapper.text()).toContain('treatmentPlans.modal.createButton')
    expect(wrapper.text()).not.toContain('treatmentPlans.modal.fromDiagnosis.createWithCount')
  })

  it('passes the added count as the vue-i18n plural argument for addedToast', async () => {
    granted.value = new Set(['treatment_plan.plans.write', 'odontogram.treatments.write'])
    mockTreatments.value = [
      makeTreatment({ id: 'diag-1', clinical_type: 'caries', teeth: [{ tooth_number: 16, surfaces: ['O'] }] })
    ]
    mockCreatePlan.mockResolvedValue({ id: 'plan-new', status: 'draft' })
    mockCreateTreatment.mockResolvedValue({ id: 'planned-1' })
    mockAddItem.mockResolvedValue({ id: 'item-1', treatment_id: 'planned-1' })

    const wrapper = await mountSuspended(TreatmentPlanModal, {
      props: {
        modelValue: false,
        patientId: 'patient-1'
      },
      global: { stubs: modalStubs }
    })

    await wrapper.setProps({ modelValue: true })
    await flushPromises()

    await wrapper.find('form').trigger('submit')
    await flushPromises()

    expect(mockTranslate).toHaveBeenCalledWith(
      'treatmentPlans.modal.fromDiagnosis.addedToast',
      { count: 1 },
      1
    )
  })
})
