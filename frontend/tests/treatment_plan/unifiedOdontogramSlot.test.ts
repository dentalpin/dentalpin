import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import ClinicalTab from '../../module_layers/patients/frontend/components/patient/ClinicalTab.vue'
import { useUnifiedOdontogramSetting, useUnifiedOdontogramState } from '#module-layers/treatment_plan/frontend/composables/useUnifiedOdontogramSetting'
import { clearSlots, registerSlot } from '~/composables/useModuleSlots'
import { PERMISSIONS } from '~/config/permissions'

const { get, put, granted, clinicRef } = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  granted: { value: new Set<string>() },
  clinicRef: {
    value: {
      id: 'clinic-1',
      settings: {} as Record<string, unknown>
    } as { id: string, settings?: Record<string, unknown> } | null
  }
}))

mockNuxtImport('useApi', () => () => ({ get, put }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (...ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))
mockNuxtImport('useClinicState', () => () => ({
  currentClinic: ref(clinicRef.value)
}))

const Prop = (name: string, props: string[]) => defineComponent({
  name,
  props,
  setup: (_, { slots }) => () => h('div', { 'data-stub': name }, slots.default?.())
})

const baseStubs = {
  ClinicalModeToggle: Prop('ClinicalModeToggle', ['modelValue']),
  HistoryMode: true,
  DiagnosisModeContainer: Prop('DiagnosisModeContainer', ['patientId', 'readonly']),
  PlansMode: Prop('PlansMode', ['patientId', 'initialPlanId']),
  AppointmentsMode: true,
  TreatmentPlanModal: true
}

describe('patient.diagnosis.view slot and useUnifiedOdontogramSetting', () => {
  beforeEach(() => {
    clearSlots('patient.diagnosis.view')
    get.mockReset()
    put.mockReset()
    granted.value = new Set()
    clinicRef.value = { id: 'clinic-1', settings: {} }
    useState<boolean>('treatmentPlan:unifiedOdontogramEnabled').value = false
    useState<string | null>('treatmentPlan:unifiedOdontogramLoadedClinic').value = null
    useState<boolean>('treatmentPlan:unifiedOdontogramSaving').value = false
  })

  afterEach(() => {
    clearSlots('patient.diagnosis.view')
  })

  it('renders classic DiagnosisModeContainer when patient.diagnosis.view resolves no entry', async () => {
    const wrapper = await mountSuspended(ClinicalTab, {
      props: { patientId: 'p-1', readonly: false },
      global: { stubs: baseStubs }
    })
    await flushPromises()

    expect(wrapper.findComponent({ name: 'DiagnosisModeContainer' }).exists()).toBe(true)
    expect(wrapper.find('[data-testid="unified-switch"]').exists()).toBe(false)
  })

  it('renders the slot component with patientId and readonly when condition matches', async () => {
    granted.value = new Set([PERMISSIONS.treatmentPlans.read])
    const CustomDiagnosisView = defineComponent({
      name: 'CustomDiagnosisView',
      props: { patientId: { type: String, required: true }, readonly: Boolean },
      setup: props => () => h('div', { 'data-testid': 'custom-diagnosis-view', 'data-patient': props.patientId, 'data-readonly': String(props.readonly) })
    })

    registerSlot('patient.diagnosis.view', {
      id: 'treatment_plan.patient.diagnosis.view',
      component: CustomDiagnosisView,
      order: 10,
      permission: PERMISSIONS.treatmentPlans.read,
      condition: () => true
    })

    const wrapper = await mountSuspended(ClinicalTab, {
      props: { patientId: 'p-42', readonly: true },
      global: { stubs: baseStubs }
    })
    await flushPromises()

    expect(wrapper.findComponent({ name: 'DiagnosisModeContainer' }).exists()).toBe(false)
    const view = wrapper.find('[data-testid="custom-diagnosis-view"]')
    expect(view.exists()).toBe(true)
    expect(view.attributes('data-patient')).toBe('p-42')
    expect(view.attributes('data-readonly')).toBe('true')
  })

  it('falls back to classic DiagnosisModeContainer when slot condition is false or permission is missing', async () => {
    const CustomDiagnosisView = defineComponent({
      name: 'CustomDiagnosisView',
      props: { patientId: String },
      setup: () => () => h('div', { 'data-testid': 'custom-diagnosis-view' })
    })
    const active = ref(false)
    registerSlot('patient.diagnosis.view', {
      id: 'treatment_plan.patient.diagnosis.view',
      component: CustomDiagnosisView,
      order: 10,
      permission: PERMISSIONS.treatmentPlans.read,
      condition: () => active.value
    })

    granted.value = new Set([PERMISSIONS.treatmentPlans.read])
    const w1 = await mountSuspended(ClinicalTab, {
      props: { patientId: 'p-1' },
      global: { stubs: baseStubs }
    })
    await flushPromises()
    expect(w1.findComponent({ name: 'DiagnosisModeContainer' }).exists()).toBe(true)
    expect(w1.find('[data-testid="custom-diagnosis-view"]').exists()).toBe(false)

    // Without plans.read, even active=true does not resolve the slot.
    active.value = true
    granted.value = new Set()
    const w2 = await mountSuspended(ClinicalTab, {
      props: { patientId: 'p-1' },
      global: { stubs: baseStubs }
    })
    await flushPromises()
    expect(w2.findComponent({ name: 'DiagnosisModeContainer' }).exists()).toBe(true)
    expect(w2.find('[data-testid="custom-diagnosis-view"]').exists()).toBe(false)
  })

  it('never fetches the setting without plans.read and stays disabled', async () => {
    clinicRef.value = { id: 'clinic-1', settings: { unified_odontogram_enabled: true } }
    granted.value = new Set()

    const setting = useUnifiedOdontogramSetting()
    expect(await setting.load()).toBe(false)
    expect(get).not.toHaveBeenCalled()
    expect(setting.enabled.value).toBe(false)
  })

  it('reads effectiveEnabled synchronously from clinic settings before load completes and persists via save', async () => {
    clinicRef.value = { id: 'clinic-1', settings: { unified_odontogram_enabled: true } }
    granted.value = new Set([PERMISSIONS.treatmentPlans.read])
    get.mockResolvedValue({ data: { unified_odontogram_enabled: true } })
    put.mockResolvedValue({ data: { unified_odontogram_enabled: false } })

    const state = useUnifiedOdontogramState()
    expect(state.effectiveEnabled.value).toBe(true)
    expect(get).not.toHaveBeenCalled()

    const setting = useUnifiedOdontogramSetting()
    expect(await setting.load()).toBe(true)
    expect(get).toHaveBeenCalledExactlyOnceWith(
      '/api/v1/treatment_plan/settings',
      { query: { clinic_id: 'clinic-1' }, errorToast: false }
    )

    // Second call is cached for the same clinic.
    await setting.load()
    expect(get).toHaveBeenCalledTimes(1)

    await setting.save(false)
    expect(put).toHaveBeenCalledExactlyOnceWith(
      '/api/v1/treatment_plan/settings',
      { unified_odontogram_enabled: false },
      { query: { clinic_id: 'clinic-1' } }
    )
    expect(setting.enabled.value).toBe(false)
    expect(state.effectiveEnabled.value).toBe(false)
  })
})
