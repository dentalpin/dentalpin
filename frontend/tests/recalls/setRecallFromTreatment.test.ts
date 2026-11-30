import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import SetRecallFromTreatmentButton from '../../module_layers/recalls/frontend/components/SetRecallFromTreatmentButton.vue'
import PlanTreatmentList from '../../module_layers/treatment_plan/frontend/components/clinical/PlanTreatmentList.vue'

// #1272: the per-treatment "Set recall" bell is gated on recalls.write, but
// it read GET /odontogram/treatments/{id} (odontogram.treatments.read) before
// opening the modal. Hygienist, assistant and receptionist got 403 and the
// modal never opened. The hosts now pass patientId in the slot ctx.

const { get } = vi.hoisted(() => ({
  // What the hygienist/assistant/receptionist get from the odontogram route.
  get: vi.fn(async () => {
    throw Object.assign(new Error('Access denied'), { statusCode: 403 })
  })
}))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))

const Prop = (name: string, props: string[]) => defineComponent({
  name,
  props,
  setup: () => () => h('div', { 'data-stub': name })
})
// Registered both ways: as a stub (layers linked, auto-import resolves the
// real modal) and as a global component (CI, no module layers).
const ModalStub = Prop('SetRecallModal', [
  'open', 'patientId', 'initialReason', 'initialTreatmentId', 'initialTreatmentCategoryKey'
])

beforeEach(() => {
  get.mockClear()
})

async function mountButton(ctx: Record<string, unknown>) {
  return mountSuspended(SetRecallFromTreatmentButton, {
    props: { ctx } as never,
    global: {
      components: { SetRecallModal: ModalStub },
      stubs: { SetRecallModal: ModalStub }
    }
  })
}

describe('SetRecallFromTreatmentButton (#1272)', () => {
  it('opens the modal from the slot ctx without reading the odontogram treatment', async () => {
    const w = await mountButton({ treatmentId: 't-1', patientId: 'p-1', status: 'planned' })
    await w.find('button').trigger('click')
    await flushPromises()

    expect(get).not.toHaveBeenCalled()
    const modal = w.findComponent({ name: 'SetRecallModal' })
    expect(modal.exists()).toBe(true)
    expect(modal.props('open')).toBe(true)
    expect(modal.props('patientId')).toBe('p-1')
    expect(modal.props('initialTreatmentId')).toBe('t-1')
    expect(modal.props('initialReason')).toBe('treatment_followup')
  })

  it('maps an optional category key in the ctx to the reason', async () => {
    const w = await mountButton({ treatmentId: 't-1', patientId: 'p-1', treatmentCategoryKey: 'implantes' })
    await w.find('button').trigger('click')
    await flushPromises()
    const modal = w.findComponent({ name: 'SetRecallModal' })
    expect(modal.props('initialReason')).toBe('implant_review')
    expect(modal.props('initialTreatmentCategoryKey')).toBe('implantes')
  })

  it('renders nothing when the host does not pass the patient', async () => {
    const w = await mountButton({ treatmentId: 't-1' })
    expect(w.find('button').exists()).toBe(false)
  })
})

describe('PlanTreatmentList forwards the patient to the item action slot (#1272)', () => {
  it('puts patientId in the odontogram.condition.actions ctx', async () => {
    vi.stubGlobal('useTreatmentPlans', () => ({}))
    const w = await mountSuspended(PlanTreatmentList, {
      props: {
        items: [{
          id: 'item-1',
          treatment_id: 't-1',
          status: 'pending',
          sequence_order: 1,
          sessions: []
        }],
        patientId: 'p-1',
        planStatus: 'active'
      } as never,
      global: {
        stubs: {
          ModuleSlot: Prop('ModuleSlot', ['name', 'ctx']),
          PlanItemDoctorChip: true,
          PlanItemSessionRow: true,
          CompletionNudgeModal: true
        }
      }
    })
    await flushPromises()
    const slots = w.findAllComponents({ name: 'ModuleSlot' })
      .filter(s => s.props('name') === 'odontogram.condition.actions')
    expect(slots.length).toBeGreaterThan(0)
    expect(slots[0]!.props('ctx')).toMatchObject({ treatmentId: 't-1', patientId: 'p-1' })
    vi.unstubAllGlobals()
  })
})
