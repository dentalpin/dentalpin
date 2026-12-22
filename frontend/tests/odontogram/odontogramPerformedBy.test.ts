import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, ref } from 'vue'
import OdontogramChart from '#module-layers/odontogram/frontend/components/odontogram/OdontogramChart.vue'
import TreatmentBar from '#module-layers/odontogram/frontend/components/odontogram/TreatmentBar.vue'
import { useOdontogram } from '#module-layers/odontogram/frontend/composables/useOdontogram'
import { useOdontogramData } from '#module-layers/odontogram/frontend/composables/useOdontogramData'
import { useOdontogramTimeline } from '#module-layers/odontogram/frontend/composables/useOdontogramTimeline'
import { useTreatments } from '#module-layers/odontogram/frontend/composables/useTreatments'
import { useTreatmentCatalog } from '#module-layers/catalog/frontend/composables/useTreatmentCatalog'

// #1629: "Performed by" next to the "Record as performed" switch reaches
// PATCH .../perform for tooth treatments and whole-mouth items, hides and
// sends nothing when off, and hover preview in planning mode never shows
// "existing".

const { get, post, patch, granted, authUser } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  granted: { value: new Set<string>() },
  authUser: { value: null as { id: string } | null }
}))

const { put, notify } = vi.hoisted(() => ({ put: vi.fn(), notify: vi.fn() }))
mockNuxtImport('useToast', () => () => ({ add: notify }))
mockNuxtImport('useApi', () => () => ({
  get,
  post,
  put,
  patch,
  del: vi.fn()
}))
mockNuxtImport('useAuth', () => () => ({ user: ref(authUser.value) }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))

vi.stubGlobal('useOdontogram', useOdontogram)
vi.stubGlobal('useOdontogramData', useOdontogramData)
vi.stubGlobal('useOdontogramTimeline', useOdontogramTimeline)
vi.stubGlobal('useTreatments', useTreatments)
vi.stubGlobal('useTreatmentCatalog', useTreatmentCatalog)
vi.stubGlobal('useTreatmentPlans', () => ({ addItem: vi.fn() }))
vi.stubGlobal('usePerformedToast', () => ({ show: vi.fn() }))
afterAll(() => vi.unstubAllGlobals())

const PATIENT = '00000000-0000-4000-8000-000000000010'
const PROF_A = { id: '44444444-4444-4444-8444-444444444441', first_name: 'Clara', last_name: 'Sintetica' }
const PROF_B = { id: '44444444-4444-4444-8444-444444444442', first_name: 'Diego', last_name: 'Prueba' }

const crown = {
  id: '55555555-5555-4555-8555-555555555551',
  internal_code: 'CRN-1',
  names: { en: 'Synthetic crown', es: 'Corona sintética' },
  default_price: '250.00',
  treatment_scope: 'tooth',
  requires_surfaces: false,
  is_diagnostic: false,
  pricing_strategy: 'flat',
  odontogram_treatment_type: 'crown',
  visualization_rules: [],
  visualization_config: {},
  clinical_category: 'restauradora',
  category_key: 'restorative',
  category_names: { en: 'Restorative' }
}

const checkup = {
  ...crown,
  id: '55555555-5555-4555-8555-555555555552',
  internal_code: 'GLB-1',
  names: { en: 'Synthetic checkup', es: 'Revisión sintética' },
  treatment_scope: 'global_mouth',
  odontogram_treatment_type: null,
  clinical_category: 'diagnostico',
  category_key: 'diagnostico',
  category_names: { en: 'Diagnosis' }
}

const ToothQuadrantStub = defineComponent({
  name: 'ToothQuadrant',
  props: {
    teeth: { type: Array, default: () => [] },
    pendingTreatment: { type: Object, default: null }
  },
  emits: ['toothClick', 'surfaceClick', 'toothContextMenu', 'toothHover', 'editTreatment'],
  template: '<div class="quadrant-stub" />'
})

function stubApi() {
  get.mockImplementation(async (url: string) => {
    if (url.includes('/auth/professionals')) return { data: [PROF_A, PROF_B] }
    if (url.includes('/catalog/odontogram-treatments')) return { data: [crown, checkup] }
    if (url.includes('/timeline')) return { data: { dates: [], total: 0 } }
    if (url.includes('/treatments')) return { data: [], total: 0 }
    if (url.includes('/odontogram')) return { data: { patient_id: PATIENT, teeth: [] } }
    return { data: [] }
  })
}

async function mountChart(mode: 'diagnosis' | 'planning' | 'full' = 'diagnosis') {
  const wrapper = await mountSuspended(OdontogramChart, {
    props: { patientId: PATIENT, mode },
    global: {
      components: { TreatmentBar },
      stubs: {
        ToothQuadrant: ToothQuadrantStub,
        GlobalTreatmentsStrip: true,
        OdontogramLegend: true,
        TreatmentListSection: true,
        ChangeHistorySection: true,
        SurfaceSelectorPopup: true,
        TreatmentEditModal: true,
        MultiToothConfirmPopup: true,
        TimelineSlider: true,
        SegmentedControl: true
      }
    }
  })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  granted.value = new Set(['odontogram.treatments.write'])
  authUser.value = { id: '99999999-9999-4999-8999-999999999999' } // receptionist
  get.mockReset()
  post.mockReset()
  patch.mockReset()
  stubApi()
})

describe('OdontogramChart performed-by on record switch (#1629)', () => {
  it('passes chosen performer id to PATCH .../perform for tooth and whole-mouth treatments, and sends nothing when off', async () => {
    post.mockImplementation(async (_url: string, body: Record<string, unknown>) => ({
      data: {
        id: body.scope === 'global_mouth' ? 'tr-global' : 'tr-tooth',
        status: body.status,
        scope: body.scope,
        clinical_type: body.clinical_type ?? 'other',
        teeth: body.tooth_numbers ? [{ tooth_number: (body.tooth_numbers as number[])[0] }] : [],
        catalog_item: { names: { en: 'Synthetic checkup' } }
      }
    }))
    patch.mockImplementation(async (url: string) => ({
      data: {
        id: url.includes('tr-global') ? 'tr-global' : 'tr-tooth',
        status: 'performed',
        scope: url.includes('tr-global') ? 'global_mouth' : 'tooth',
        clinical_type: 'crown',
        teeth: url.includes('tr-global') ? [] : [{ tooth_number: 16 }],
        catalog_item: { names: { en: 'Synthetic checkup' } }
      }
    }))

    const wrapper = await mountChart('diagnosis')
    expect(wrapper.find('[data-testid="record-performed-by"]').exists()).toBe(false)

    // Turn switch ON → picker appears.
    await wrapper.find('[data-testid="record-performed-toggle"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="record-performed-by"]').exists()).toBe(true)

    // Choose PROF_B.
    const picker = wrapper.findComponent({ name: 'PerformedBySelect' })
    picker.vm.$emit('update:modelValue', PROF_B.id)
    await flushPromises()

    // 1. Tooth treatment: select crown, click tooth 16 → PATCH .../perform carries performed_by = PROF_B.id.
    const restTab = wrapper.findAll('button.category-tab').find(b => /Restorative|Restauradora/i.test(b.text()))
    await restTab!.trigger('click')
    await flushPromises()
    const crownBtn = wrapper.findAll('button.treatment-btn').find(b => b.text().includes('Synthetic crown'))
    await crownBtn!.trigger('click')
    await flushPromises()

    wrapper.findComponent(ToothQuadrantStub).vm.$emit('toothClick', 16)
    await flushPromises()

    expect(patch).toHaveBeenCalledWith(
      '/api/v1/odontogram/treatments/tr-tooth/perform',
      { notes: undefined, performed_by: PROF_B.id },
      expect.anything()
    )

    // 2. Whole-mouth treatment while switch stays ON → keeps PROF_B.id.
    const globalsTab = wrapper.findAll('button.category-tab').find(b => /Whole mouth|Boca completa/.test(b.text()))
    await globalsTab!.trigger('click')
    await flushPromises()
    const checkupBtn = wrapper.findAll('button.treatment-btn').find(b => b.text().includes('Synthetic checkup'))
    await checkupBtn!.trigger('click')
    await flushPromises()

    expect(patch).toHaveBeenCalledWith(
      '/api/v1/odontogram/treatments/tr-global/perform',
      { notes: undefined, performed_by: PROF_B.id },
      expect.anything()
    )

    // 3. Turn switch OFF → picker hidden, plain create sends no performedBy and does not call perform.
    patch.mockReset()
    post.mockClear()
    await wrapper.find('[data-testid="record-performed-toggle"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="record-performed-by"]').exists()).toBe(false)

    const restTabOff = wrapper.findAll('button.category-tab').find(b => /Restorative|Restauradora/i.test(b.text()))
    await restTabOff!.trigger('click')
    await flushPromises()
    const crownBtnOff = wrapper.findAll('button.treatment-btn').find(b => b.text().includes('Synthetic crown'))
    await crownBtnOff!.trigger('click')
    await flushPromises()
    wrapper.findComponent(ToothQuadrantStub).vm.$emit('toothClick', 16)
    await flushPromises()

    expect(patch).not.toHaveBeenCalled()
    expect(post).toHaveBeenCalledWith(
      `/api/v1/odontogram/patients/${PATIENT}/treatments`,
      expect.not.objectContaining({ performed_by: expect.anything() }),
      expect.anything()
    )
  })

  it('hover preview in planning mode does not show "existing" even if recordPerformed was turned on', async () => {
    // Start in full mode, turn on recordPerformed, then switch to planning mode.
    const wrapper = await mountChart('full')
    await wrapper.find('[data-testid="record-performed-toggle"]').trigger('click')
    await flushPromises()

    await wrapper.setProps({ mode: 'planning' })
    await flushPromises()

    const restTab = wrapper.findAll('button.category-tab').find(b => /Restorative|Restauradora/i.test(b.text()))
    await restTab!.trigger('click')
    await flushPromises()
    const crownBtn = wrapper.findAll('button.treatment-btn').find(b => b.text().includes('Synthetic crown'))
    await crownBtn!.trigger('click')
    await flushPromises()

    const pending = wrapper.findComponent(ToothQuadrantStub).props('pendingTreatment') as { type: string, status: string } | null
    expect(pending).toEqual({ type: 'crown', status: 'planned' })
  })
})

it('hints once after explicitly planning a treatment in Diagnosis (#1658)', async () => {
  notify.mockClear()
  put.mockResolvedValue({ data: { id: 't1', status: 'planned', teeth: [] } })
  const wrapper = await mountChart('planning')
  const edit = async (data: Record<string, string>) => {
    wrapper.findComponent({ name: 'TreatmentEditModal' }).vm.$emit('update', 't1', data)
    await flushPromises()
  }
  const hints = () => notify.mock.calls.filter(([toast]) => toast.color === 'info')
  await edit({ status: 'planned' })
  await wrapper.setProps({ mode: 'diagnosis' })
  await edit({ notes: 'Updated' })
  expect(hints()).toHaveLength(0)
  await edit({ status: 'planned' })
  await edit({ status: 'planned' })
  expect(hints()).toHaveLength(1)
})
