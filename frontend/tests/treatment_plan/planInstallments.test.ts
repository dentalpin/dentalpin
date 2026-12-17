import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import TreatmentBar from '#module-layers/odontogram/frontend/components/odontogram/TreatmentBar.vue'
import { useTreatmentCatalog } from '#module-layers/catalog/frontend/composables/useTreatmentCatalog'
import ChangeInstallmentsModal from '../../module_layers/treatment_plan/frontend/components/clinical/modals/ChangeInstallmentsModal.vue'
import PlanTreatmentList from '../../module_layers/treatment_plan/frontend/components/clinical/PlanTreatmentList.vue'
import {
  DEFAULT_RECURRING_INSTALLMENTS,
  buildInstallmentLabels,
  parseAddInstallments,
  parseChangeInstallments
} from '../../app/utils/planInstallments'
import type { PlannedTreatmentItem } from '../../app/types'

const { get, createGlobalTreatment, addItem, granted } = vi.hoisted(() => ({
  get: vi.fn(),
  createGlobalTreatment: vi.fn(),
  addItem: vi.fn(),
  granted: { value: new Set<string>() }
}))

mockNuxtImport('useApi', () => () => ({
  get,
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  del: vi.fn()
}))
mockNuxtImport('useAuth', () => () => ({ user: ref(null) }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))
mockNuxtImport('useCurrency', () => () => ({
  format: (v: number | undefined) => `${Number(v ?? 0).toFixed(2)} €`,
  symbol: () => '€'
}))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params?: Record<string, unknown>) => {
    if (key === 'clinical.plans.instalments.sessionLabel') {
      return `Instalment ${params?.n}/${params?.total}`
    }
    if (key === 'clinical.plans.instalments.errors.belowCompleted') {
      return `Cannot be less than ${params?.count} completed`
    }
    if (key === 'clinical.plans.instalments.errors.addRange') {
      return `Enter a number between ${params?.min} and ${params?.max}`
    }
    return key
  },
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))

vi.stubGlobal('useTreatmentCatalog', useTreatmentCatalog)
vi.stubGlobal('useTreatments', () => ({ createGlobalTreatment }))
vi.stubGlobal('useTreatmentPlans', () => ({ addItem }))
vi.stubGlobal('usePerformedToast', () => ({ show: vi.fn() }))
afterAll(() => vi.unstubAllGlobals())

const PATIENT = '00000000-0000-4000-8000-000000000001'
const PLAN = '00000000-0000-4000-8000-000000000099'

const regularGlobal = {
  id: '11111111-1111-4111-8111-111111111111',
  internal_code: 'GLB-CLEAN',
  names: { en: 'Cleaning', es: 'Limpieza' },
  default_price: '60.00',
  treatment_scope: 'global_mouth',
  requires_surfaces: false,
  is_diagnostic: false,
  is_recurring: false,
  pricing_strategy: 'flat',
  odontogram_treatment_type: null,
  visualization_rules: [],
  visualization_config: {},
  clinical_category: null,
  category_key: 'prevencion',
  category_names: { en: 'Prevention', es: 'Prevención' }
}

const recurringMonthly = {
  ...regularGlobal,
  id: '22222222-2222-4222-8222-222222222222',
  internal_code: 'ORTHO-FEE',
  names: { en: 'Monthly ortho fee', es: 'Cuota mensual ortodoncia' },
  default_price: '120.00',
  is_recurring: true,
  category_key: 'ortodoncia',
  category_names: { en: 'Orthodontics', es: 'Ortodoncia' }
}

function makePlanItem(total: number, completed: number): PlannedTreatmentItem {
  return {
    id: 'item-1',
    clinic_id: 'clinic-1',
    treatment_plan_id: PLAN,
    treatment_id: 'treat-1',
    sequence_order: 1,
    status: 'pending',
    completed_without_appointment: false,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    treatment: {
      id: 'treat-1',
      clinical_type: 'other',
      scope: 'global_mouth',
      status: 'planned',
      price_snapshot: String(total * 120),
      teeth: [],
      catalog_item: {
        id: recurringMonthly.id,
        internal_code: 'ORTHO-FEE',
        names: { en: 'Monthly ortho fee', es: 'Cuota mensual ortodoncia' },
        default_price: '120.00',
        is_recurring: true
      }
    },
    sessions: Array.from({ length: total }, (_, idx) => ({
      id: `sess-${idx + 1}`,
      sequence: idx + 1,
      label: `Instalment ${idx + 1}/${total}`,
      amount: '120.00',
      status: idx < completed ? 'completed' : 'pending'
    }))
  }
}

beforeEach(() => {
  granted.value = new Set(['odontogram.treatments.write'])
  get.mockReset()
  get.mockImplementation(async (url: string) => {
    if (url.includes('/catalog/odontogram-treatments')) {
      return { data: [regularGlobal, recurringMonthly] }
    }
    return { data: [] }
  })
  createGlobalTreatment.mockReset()
  createGlobalTreatment.mockResolvedValue({
    id: 'created-treat-1',
    clinical_type: 'other',
    status: 'planned',
    catalog_item: { names: { en: 'Monthly ortho fee' } }
  })
  addItem.mockReset()
  addItem.mockResolvedValue({ id: 'plan-item-1' })
})

describe('planInstallments pure helpers', () => {
  it('validates add-item instalments (empty or integer 2..120)', () => {
    expect(parseAddInstallments('')).toEqual({ valid: true, value: null, errorKey: null })
    expect(parseAddInstallments(null)).toEqual({ valid: true, value: null, errorKey: null })
    expect(parseAddInstallments(2)).toEqual({ valid: true, value: 2, errorKey: null })
    expect(parseAddInstallments('18')).toEqual({ valid: true, value: 18, errorKey: null })
    expect(parseAddInstallments(120)).toEqual({ valid: true, value: 120, errorKey: null })
    expect(parseAddInstallments(1)).toEqual({ valid: false, value: null, errorKey: 'outOfRange' })
    expect(parseAddInstallments(121)).toEqual({ valid: false, value: null, errorKey: 'outOfRange' })
    expect(parseAddInstallments(3.5)).toEqual({ valid: false, value: null, errorKey: 'invalidInteger' })
    expect(parseAddInstallments('abc')).toEqual({ valid: false, value: null, errorKey: 'invalidInteger' })
  })

  it('validates change-instalments count against completed sessions', () => {
    expect(parseChangeInstallments(15, 3)).toEqual({ valid: true, value: 15, errorKey: null })
    expect(parseChangeInstallments(3, 3)).toEqual({ valid: true, value: 3, errorKey: null })
    expect(parseChangeInstallments(2, 3)).toEqual({
      valid: false,
      value: null,
      errorKey: 'belowCompleted'
    })
    expect(parseChangeInstallments(121, 3)).toEqual({
      valid: false,
      value: null,
      errorKey: 'outOfRange'
    })
  })

  it('builds localized k/N labels', () => {
    const esT = (_: string, p?: Record<string, unknown>) => `Cuota ${p?.n}/${p?.total}`
    expect(buildInstallmentLabels(3, esT)).toEqual(['Cuota 1/3', 'Cuota 2/3', 'Cuota 3/3'])
  })
})

describe('TreatmentBar instalments field and recurring picker', () => {
  it('shows instalments field only when adding to a plan (hidden without plan or in diagnosis)', async () => {
    const noPlan = await mountSuspended(TreatmentBar, {
      props: { selectedStatus: 'planned', patientId: PATIENT, mode: 'full', selectedPlanId: null }
    })
    await flushPromises()
    expect(noPlan.find('[data-testid="plan-installments-input"]').exists()).toBe(false)

    const diagnosis = await mountSuspended(TreatmentBar, {
      props: { selectedStatus: 'existing', patientId: PATIENT, mode: 'diagnosis', selectedPlanId: PLAN }
    })
    await flushPromises()
    expect(diagnosis.find('[data-testid="plan-installments-input"]').exists()).toBe(false)

    const planning = await mountSuspended(TreatmentBar, {
      props: {
        selectedStatus: 'planned',
        patientId: PATIENT,
        mode: 'planning',
        selectedPlanId: PLAN,
        planContextTitle: 'Ortho Plan'
      }
    })
    await flushPromises()
    expect(planning.find('[data-testid="plan-installments-input"]').exists()).toBe(true)
  })

  it('validates invalid instalments input and blocks adding', async () => {
    const wrapper = await mountSuspended(TreatmentBar, {
      props: {
        selectedStatus: 'planned',
        patientId: PATIENT,
        mode: 'planning',
        selectedPlanId: PLAN,
        planContextTitle: 'Ortho Plan'
      }
    })
    await flushPromises()

    const input = wrapper.find('[data-testid="plan-installments-input"]')
    await input.setValue('1')
    await flushPromises()
    expect(wrapper.find('[data-testid="plan-installments-error"]').text()).toContain('2')

    // Switch to Globals tab and click regular item -> blocked by validation error
    const globalsTab = wrapper.findAll('.category-tab').find(b => b.text().includes('odontogram.globals.category'))
    expect(globalsTab).toBeTruthy()
    await globalsTab!.trigger('click')
    await flushPromises()

    const cleanBtn = wrapper.findAll('.treatment-btn').find(b => b.text().includes('Cleaning'))
    expect(cleanBtn).toBeTruthy()
    await cleanBtn!.trigger('click')
    await flushPromises()
    expect(addItem).not.toHaveBeenCalled()
  })

  it('passes N and k/N labels when adding a global item with valid N', async () => {
    const wrapper = await mountSuspended(TreatmentBar, {
      props: {
        selectedStatus: 'planned',
        patientId: PATIENT,
        mode: 'planning',
        selectedPlanId: PLAN,
        planContextTitle: 'Ortho Plan'
      }
    })
    await flushPromises()

    await wrapper.find('[data-testid="plan-installments-input"]').setValue('18')
    const globalsTab = wrapper.findAll('.category-tab').find(b => b.text().includes('odontogram.globals.category'))
    await globalsTab!.trigger('click')
    await flushPromises()

    const cleanBtn = wrapper.findAll('.treatment-btn').find(b => b.text().includes('Cleaning'))
    await cleanBtn!.trigger('click')
    await flushPromises()

    expect(addItem).toHaveBeenCalledWith(PLAN, {
      treatment_id: 'created-treat-1',
      installments: 18,
      installment_labels: Array.from({ length: 18 }, (_, i) => `Instalment ${i + 1}/18`)
    })
  })

  it('opens recurring picker prefilled to 12 for is_recurring global items', async () => {
    const wrapper = await mountSuspended(TreatmentBar, {
      props: {
        selectedStatus: 'planned',
        patientId: PATIENT,
        mode: 'planning',
        selectedPlanId: PLAN,
        planContextTitle: 'Ortho Plan'
      }
    })
    await flushPromises()

    const globalsTab = wrapper.findAll('.category-tab').find(b => b.text().includes('odontogram.globals.category'))
    await globalsTab!.trigger('click')
    await flushPromises()

    const feeBtn = wrapper.findAll('.treatment-btn').find(b => b.text().includes('Monthly ortho fee'))
    expect(feeBtn).toBeTruthy()
    await feeBtn!.trigger('click')
    await flushPromises()

    const picker = wrapper.find('[data-testid="recurring-picker"]')
    expect(picker.exists()).toBe(true)
    const pickerInput = wrapper.find('[data-testid="recurring-installments-input"]')
    expect((pickerInput.element as HTMLInputElement).value).toBe(String(DEFAULT_RECURRING_INSTALLMENTS))
    expect(wrapper.find('[data-testid="recurring-picker-preview"]').text()).toContain('1440.00')

    await wrapper.find('[data-testid="recurring-picker-confirm"]').trigger('click')
    await flushPromises()

    expect(addItem).toHaveBeenCalledWith(PLAN, {
      treatment_id: 'created-treat-1',
      installments: 12,
      installment_labels: Array.from({ length: 12 }, (_, i) => `Instalment ${i + 1}/12`)
    })
  })
})

describe('ChangeInstallmentsModal & PlanTreatmentList action', () => {
  it('shows change-instalments button only when editable and emits item id', async () => {
    const item = makePlanItem(18, 3)
    const editable = await mountSuspended(PlanTreatmentList, {
      props: { items: [item], readonly: false, planStatus: 'draft' },
      global: {
        stubs: {
          PlanItemDoctorChip: true,
          CompletionNudgeModal: true,
          ModuleSlot: true
        }
      }
    })
    await flushPromises()
    const btn = editable.find('[data-testid="change-installments-btn"]')
    expect(btn.exists()).toBe(true)
    await btn.trigger('click')
    expect(editable.emitted('item-change-installments')).toEqual([['item-1']])

    const ro = await mountSuspended(PlanTreatmentList, {
      props: { items: [item], readonly: true, planStatus: 'active' },
      global: {
        stubs: {
          PlanItemDoctorChip: true,
          CompletionNudgeModal: true,
          ModuleSlot: true
        }
      }
    })
    await flushPromises()
    expect(ro.find('[data-testid="change-installments-btn"]').exists()).toBe(false)
  })

  it('refuses going below completed sessions and emits k/N labels on valid save', async () => {
    const item = makePlanItem(18, 3)
    const wrapper = await mountSuspended(ChangeInstallmentsModal, {
      props: {
        open: true,
        item,
        itemName: 'Monthly ortho fee',
        loading: false
      },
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

    expect(wrapper.find('[data-testid="change-installments-completed-hint"]').exists()).toBe(true)

    // Attempt N=2 with 3 completed -> error shown, submit disabled
    const input = wrapper.find('[data-testid="change-installments-input"]')
    await input.setValue('2')
    await flushPromises()
    expect(wrapper.find('[data-testid="change-installments-error"]').text()).toContain('3')
    expect(wrapper.find('[data-testid="change-installments-submit"]').attributes('disabled')).toBeDefined()

    // Change 18 -> 20 -> preview updates to 2400 and submits k/20 labels
    await input.setValue('20')
    await flushPromises()
    expect(wrapper.find('[data-testid="change-installments-error"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="change-installments-preview"]').text()).toContain('2400.00')

    await wrapper.find('form').trigger('submit')
    await flushPromises()

    const emitted = wrapper.emitted('confirm') as Array<[{ installments: number, installment_labels: string[] }]>
    expect(emitted).toHaveLength(1)
    expect(emitted[0]![0]!.installments).toBe(20)
    expect(emitted[0]![0]!.installment_labels).toEqual(
      Array.from({ length: 20 }, (_, i) => `Instalment ${i + 1}/20`)
    )
  })
})
