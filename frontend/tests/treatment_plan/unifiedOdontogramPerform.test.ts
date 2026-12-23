import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import UnifiedOdontogramView from '#module-layers/treatment_plan/frontend/components/clinical/UnifiedOdontogramView.vue'
import { useUnifiedOdontogram } from '#module-layers/treatment_plan/frontend/composables/useUnifiedOdontogram'
import PerformedTreatmentFields from '#module-layers/odontogram/frontend/components/odontogram/PerformedTreatmentFields.vue'
import { useVisitProfessional } from '#module-layers/odontogram/frontend/composables/useVisitProfessional'
import { useTreatmentKind } from '#module-layers/odontogram/frontend/composables/useTreatmentKind'
import { useTreatmentCatalog } from '#module-layers/catalog/frontend/composables/useTreatmentCatalog'
import { clinicToday } from '~~/app/utils/wallClock'

const PATIENT = '00000000-0000-4000-8000-000000000010'
const CLINIC = '00000000-0000-4000-8000-000000000001'
const PROF_A = { id: '44444444-4444-4444-8444-444444444441', first_name: 'Clara', last_name: 'Sintetica' }
const PROF_B = { id: '44444444-4444-4444-8444-444444444442', first_name: 'Diego', last_name: 'Prueba' }

const { get, post, patch, del, granted, performedToastShow } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  del: vi.fn(),
  granted: { value: new Set<string>() },
  performedToastShow: vi.fn()
}))

mockNuxtImport('useApi', () => () => ({ get, post, patch, del }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (k: string) => k, locale: ref('en') }))
mockNuxtImport('useCurrency', () => () => ({ symbol: () => '€', format: (value: number | string) => `${value} €` }))
mockNuxtImport('useRoute', () => () => ({ query: {} }))
mockNuxtImport('useAuth', () => () => ({ user: ref(null) }))
mockNuxtImport('useClinicState', () => () => ({
  currentClinic: ref({ id: CLINIC, timezone: 'Europe/Madrid' })
}))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (...ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))

vi.stubGlobal('useUnifiedOdontogram', useUnifiedOdontogram)
vi.stubGlobal('useVisitProfessional', useVisitProfessional)
vi.stubGlobal('useTreatmentKind', useTreatmentKind)
vi.stubGlobal('useTreatmentCatalog', useTreatmentCatalog)
vi.stubGlobal('usePerformedToast', () => ({ show: performedToastShow }))
afterAll(() => vi.unstubAllGlobals())

function todayIso(hour = '10:00:00') {
  return `${clinicToday('Europe/Madrid')}T${hour}+01:00`
}

const plannedTreatment = {
  id: 't-1',
  status: 'planned',
  clinical_type: 'filling_composite',
  scope: 'tooth',
  catalog_item_id: '55555555-5555-4555-8555-555555555551',
  catalog_item: { names: { en: 'Composite filling' } },
  teeth: [{ tooth_number: 16, surfaces: ['M', 'O'] }],
  price_snapshot: '85.00'
}

const PerformedBySelectStub = defineComponent({
  name: 'PerformedBySelect',
  props: {
    modelValue: { type: String, default: null },
    defaultId: { type: String, default: null },
    fallbackDefaultId: { type: String, default: null },
    disabled: Boolean
  },
  emits: ['update:modelValue', 'update:open', 'ready'],
  setup(props, { emit }) {
    onMounted(() => {
      const initial = props.defaultId ?? props.fallbackDefaultId ?? null
      if (initial) emit('update:modelValue', initial)
      emit('ready')
    })
    return () => h('select', {
      'data-testid': 'performed-by-select',
      'value': props.modelValue ?? '',
      'onChange': (e: Event) => emit('update:modelValue', (e.target as HTMLSelectElement).value || null)
    }, [
      h('option', { value: '' }, '—'),
      h('option', { value: PROF_A.id }, `${PROF_A.first_name} ${PROF_A.last_name}`),
      h('option', { value: PROF_B.id }, `${PROF_B.first_name} ${PROF_B.last_name}`)
    ])
  }
})

function setupApi(appointments: Array<{ patient_id: string, status: string, start_time: string, professional_id: string }> = []) {
  get.mockImplementation(async (url: string, config?: { query?: Record<string, string> }) => {
    if (url === '/api/v1/treatment_plan/settings') return { data: { unified_odontogram_enabled: true } }
    if (url === `/api/v1/odontogram/patients/${PATIENT}/treatments`) return { data: [plannedTreatment], total: 1 }
    if (url === '/api/v1/treatment_plan/treatment-plans') {
      return { data: config?.query?.status === 'draft' ? [{ id: 'draft-1' }] : [] }
    }
    if (url === '/api/v1/treatment_plan/treatment-plans/draft-1') {
      return { data: { id: 'draft-1', status: 'draft', items: [{ id: 'item-1', treatment_id: 't-1', status: 'pending', sessions: [{ status: 'pending' }] }] } }
    }
    if (url.startsWith('/api/v1/agenda/appointments')) {
      return { data: appointments, total: appointments.length }
    }
    throw new Error(`Unexpected GET ${url}`)
  })
  post.mockImplementation(async (url: string) => {
    if (url === `/api/v1/odontogram/patients/${PATIENT}/treatments/price-preview`) {
      return { data: { price: '85.00', catalog_names: { en: 'Composite filling' } } }
    }
    throw new Error(`Unexpected POST ${url}`)
  })
  patch.mockResolvedValue({
    data: { ...plannedTreatment, status: 'performed', performed_by: PROF_A.id, price_snapshot: '70.00' }
  })
}

async function mountView() {
  const wrapper = await mountSuspended(UnifiedOdontogramView, {
    attachTo: document.body,
    props: { patientId: PATIENT },
    global: {
      components: { PerformedTreatmentFields },
      stubs: {
        DiagnosisModeContainer: true,
        OdontogramChart: true,
        ModuleSlot: true,
        ConfirmPlanModal: true,
        PerformedBySelect: PerformedBySelectStub,
        Money: defineComponent({
          props: { value: [String, Number] },
          setup: props => () => h('span', { 'data-testid': 'money-readonly' }, String(props.value))
        }),
        UModal: defineComponent({
          props: { open: Boolean, title: String },
          emits: ['update:open'],
          template: '<div v-if="open" data-testid="perform-modal"><slot name="body" /><slot name="footer" /></div>'
        })
      }
    }
  })
  await flushPromises()
  return wrapper
}

describe('UnifiedOdontogramView mark-performed confirmation (#1813 alignment)', () => {
  beforeEach(() => {
    get.mockReset()
    post.mockReset()
    patch.mockReset()
    del.mockReset()
    performedToastShow.mockReset()
    granted.value = new Set([
      'odontogram.treatments.read',
      'odontogram.treatments.write',
      'odontogram.treatments.price_override',
      'treatment_plan.plans.read',
      'treatment_plan.plans.write',
      'agenda.appointments.read'
    ])
  })

  it('defaults professional from today appointment, allows price override, and records in one PATCH', async () => {
    setupApi([{ patient_id: PATIENT, status: 'in_treatment', start_time: todayIso(), professional_id: PROF_A.id }])
    const wrapper = await mountView()

    // Select the planned line from the list.
    await wrapper.find('[data-testid="unified-section-draft"] button').trigger('click')
    await flushPromises()

    // Click "Mark as performed" to open the confirmation modal.
    await wrapper.find('[data-testid="mark-performed"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="perform-modal"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('odontogram.performed.fromAppointment')

    // Edit price from 85.00 to 70.00.
    const priceInput = wrapper.find('[data-testid="perform-modal"] input')
    expect(priceInput.exists()).toBe(true)
    await priceInput.setValue('70.00')
    await flushPromises()

    // Confirm and verify single PATCH with performed_by + overridden price (no price-preview POST needed).
    await wrapper.find('[data-testid="confirm-mark-performed"]').trigger('click')
    await flushPromises()

    expect(post).not.toHaveBeenCalled()
    expect(patch).toHaveBeenCalledExactlyOnceWith(
      '/api/v1/odontogram/treatments/t-1/perform',
      { performed_by: PROF_A.id, price: '70.00' },
      { query: { clinic_id: CLINIC }, errorToast: false }
    )
    expect(performedToastShow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
      patientId: PATIENT
    }))
    expect(wrapper.find('[data-testid="perform-modal"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('renders amount read-only without price_override and omits price from PATCH', async () => {
    granted.value.delete('odontogram.treatments.price_override')
    setupApi([{ patient_id: PATIENT, status: 'confirmed', start_time: todayIso(), professional_id: PROF_A.id }])
    const wrapper = await mountView()

    await wrapper.find('[data-testid="unified-section-draft"] button').trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="mark-performed"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="perform-modal"] input').exists()).toBe(false)
    expect(wrapper.find('[data-testid="money-readonly"]').text()).toBe('85.00')

    await wrapper.find('[data-testid="confirm-mark-performed"]').trigger('click')
    await flushPromises()

    expect(patch).toHaveBeenCalledExactlyOnceWith(
      '/api/v1/odontogram/treatments/t-1/perform',
      { performed_by: PROF_A.id },
      { query: { clinic_id: CLINIC }, errorToast: false }
    )
    wrapper.unmount()
  })

  it('closes the confirmation on Escape without saving', async () => {
    setupApi([{ patient_id: PATIENT, status: 'confirmed', start_time: todayIso(), professional_id: PROF_A.id }])
    const wrapper = await mountView()

    await wrapper.find('[data-testid="unified-section-draft"] button').trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="mark-performed"]').trigger('click')
    await flushPromises()

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await flushPromises()

    expect(wrapper.find('[data-testid="perform-modal"]').exists()).toBe(false)
    expect(patch).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
