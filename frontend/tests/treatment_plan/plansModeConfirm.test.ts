import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import TreatmentPlanMiniCard from '../../module_layers/treatment_plan/frontend/components/treatment-plans/TreatmentPlanMiniCard.vue'
import PlansMode from '../../module_layers/treatment_plan/frontend/components/clinical/PlansMode.vue'

// #1332: the draft card in the patient's Clinical tab offered "Activate",
// which sent PATCH /status {status: 'active'} — a transition the state
// machine always refuses (400). A draft leaves draft through Confirm
// (POST /confirm, plans.confirm), as on the plan detail view.

const granted = vi.hoisted(() => ({ value: new Set<string>() }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (...ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))

const DRAFT = {
  id: 'plan-1',
  clinic_id: 'c',
  patient_id: 'p-1',
  plan_number: 'PLAN-2026-0001',
  status: 'draft',
  created_by: 'u',
  created_at: '',
  updated_at: '',
  item_count: 2,
  completed_count: 0,
  total: 120
}

const { confirmPlan, updatePlanStatus, fetchPlans, plansApi } = vi.hoisted(() => {
  const confirmPlan = vi.fn(async (id: string) => ({ id, status: 'pending', budget_id: 'b-1' }))
  const updatePlanStatus = vi.fn(async () => null)
  const fetchPlans = vi.fn(async () => {})
  return { confirmPlan, updatePlanStatus, fetchPlans, plansApi: { current: (() => ({})) as () => unknown } }
})
plansApi.current = () => ({
  plans: ref([DRAFT]),
  total: ref(1),
  loading: ref(false),
  fetchPlans,
  fetchPlan: vi.fn(),
  updatePlanStatus,
  confirmPlan,
  generateBudget: vi.fn()
})
// With module layers registered (a local dev setup), PlansMode's
// auto-import resolves to the layer composable file, so mock that module;
// CI's frontend-test registers no layers, so also provide it as a global.
vi.mock('../../module_layers/treatment_plan/frontend/composables/useTreatmentPlans', () => ({
  useTreatmentPlans: () => plansApi.current()
}))
vi.stubGlobal('useTreatmentPlans', () => plansApi.current())
afterAll(() => vi.unstubAllGlobals())
afterEach(() => {
  granted.value = new Set()
  vi.clearAllMocks()
})

const CONFIRM = 'treatmentPlans.actions.confirm'
const labels = (w: { findAll: (s: string) => Array<{ text: () => string }> }) =>
  w.findAll('button').map(b => b.text())

describe('TreatmentPlanMiniCard draft action (#1332)', () => {
  async function mountCard(perms: string[], plan: Record<string, unknown> = {}) {
    granted.value = new Set(perms)
    return mountSuspended(TreatmentPlanMiniCard, { props: { plan: { ...DRAFT, ...plan } as never } })
  }

  it('offers Confirm on a draft with items and emits confirm, not activate', async () => {
    const w = await mountCard(['treatment_plan.plans.confirm'])
    expect(labels(w)).toContain(CONFIRM)
    expect(labels(w)).not.toContain('treatmentPlans.activate')
    await w.findAll('button').find(b => b.text() === CONFIRM)!.trigger('click')
    expect(w.emitted('confirm')?.[0]?.[0]).toMatchObject({ id: 'plan-1' })
    expect(w.emitted('activate')).toBeUndefined()
  })

  it('hides Confirm without plans.confirm, on an empty draft, and off draft', async () => {
    expect(labels(await mountCard(['treatment_plan.plans.write']))).not.toContain(CONFIRM)
    expect(labels(await mountCard(['treatment_plan.plans.confirm'], { item_count: 0 }))).not.toContain(CONFIRM)
    expect(labels(await mountCard(['treatment_plan.plans.confirm'], { status: 'pending' }))).not.toContain(CONFIRM)
  })
})

describe('PlansMode confirms a draft from its card (#1332)', () => {
  const ListStub = defineComponent({
    name: 'PlansListView',
    props: ['plans'],
    emits: ['confirm-plan', 'activate-plan'],
    setup: () => () => h('div', { 'data-stub': 'PlansListView' })
  })
  const ModalStub = defineComponent({
    name: 'ConfirmPlanModal',
    props: ['open', 'planNumber', 'itemCount', 'totalEstimated', 'loading'],
    emits: ['confirm', 'cancel', 'update:open'],
    setup: () => () => h('div', { 'data-stub': 'ConfirmPlanModal' })
  })

  it('opens the confirm modal and calls POST /confirm, never PATCH status', async () => {
    granted.value = new Set(['treatment_plan.plans.confirm'])
    const w = await mountSuspended(PlansMode, {
      props: { patientId: 'p-1' },
      global: {
        components: { PlansListView: ListStub },
        stubs: {
          PlansListView: ListStub,
          ConfirmPlanModal: ModalStub,
          PlanDetailView: true,
          TreatmentPlanModal: true
        }
      }
    })
    await flushPromises()

    const list = w.findComponent({ name: 'PlansListView' })
    list.vm.$emit('confirm-plan', DRAFT)
    // The old card event: on main it sent PATCH /status {status: 'active'}.
    list.vm.$emit('activate-plan', DRAFT)
    await flushPromises()
    expect(updatePlanStatus).not.toHaveBeenCalled()

    const modal = w.findComponent({ name: 'ConfirmPlanModal' })
    expect(modal.props('open')).toBe(true)
    expect(modal.props('planNumber')).toBe('PLAN-2026-0001')
    expect(modal.props('itemCount')).toBe(2)

    fetchPlans.mockClear()
    modal.vm.$emit('confirm')
    await flushPromises()

    expect(confirmPlan).toHaveBeenCalledWith('plan-1')
    expect(updatePlanStatus).not.toHaveBeenCalled()
    expect(fetchPlans).toHaveBeenCalled()
    expect(w.findComponent({ name: 'ConfirmPlanModal' }).props('open')).toBe(false)
  })
})
