import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import PlanDetailView from '../../module_layers/treatment_plan/frontend/components/clinical/PlanDetailView.vue'
import ClinicalTab from '../../module_layers/patients/frontend/components/patient/ClinicalTab.vue'

// #1270: every action on the plan screen follows the permission of the
// route it calls (plans.write / confirm / close / reactivate), not one
// `readonly` flag the patient file derived from odontogram.write and the
// standalone page never set.

const granted = vi.hoisted(() => ({ value: new Set<string>() }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (...ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
get.mockResolvedValue({ data: [] })
mockNuxtImport('useApi', () => () => ({ get, post, put: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))
// Layer locales are not loaded in the test app: echo the key.
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))
// CI's frontend-test registers no module layers, so the layer composables
// are not auto-imported there: provide them as globals.
vi.stubGlobal('useTreatmentPlans', () => ({
  completeItem: vi.fn(),
  completeSession: vi.fn(),
  cancelSession: vi.fn(),
  updateItemInstallments: vi.fn(),
  removeItem: vi.fn(),
  reorderItems: vi.fn(),
  changeItemDoctor: vi.fn(),
  fetchPlan: vi.fn(),
  loading: ref(false),
  confirmPlan: vi.fn(),
  reopenPlan: vi.fn(),
  closePlan: vi.fn(),
  reactivatePlan: vi.fn(),
  logContact: vi.fn()
}))
vi.stubGlobal('useClinicalNotes', () => ({ createNote: vi.fn() }))
afterAll(() => vi.unstubAllGlobals())
afterEach(() => {
  get.mockReset().mockResolvedValue({ data: [] })
  post.mockReset()
  granted.value = new Set()
})

// Role grants as the manifests define them (treatment_plan, odontogram, agenda).
const ROLES: Record<string, string[]> = {
  dentist: [
    'treatment_plan.plans.read', 'treatment_plan.plans.write', 'treatment_plan.plans.confirm',
    'treatment_plan.plans.close', 'treatment_plan.plans.reactivate',
    'odontogram.read', 'odontogram.write', 'odontogram.treatments.read', 'odontogram.treatments.write',
    'agenda.appointments.write', 'budget.read'
  ],
  hygienist: ['treatment_plan.plans.read', 'odontogram.read', 'odontogram.write', 'agenda.appointments.write'],
  assistant: ['treatment_plan.plans.read', 'treatment_plan.plans.write', 'odontogram.read', 'agenda.appointments.write'],
  receptionist: [
    'treatment_plan.plans.read', 'treatment_plan.plans.write',
    'treatment_plan.plans.close', 'treatment_plan.plans.reactivate', 'agenda.appointments.write'
  ]
}

const Prop = (name: string, props: string[]) => defineComponent({
  name,
  props,
  setup: (_, { slots }) => () => h('div', { 'data-stub': name }, slots.default?.())
})

const stubs = {
  OdontogramChart: Prop('OdontogramChart', ['mode', 'patientId', 'planId', 'planTitle', 'highlightedTeethProp', 'highlightedGlobalIds']),
  PlanTreatmentList: Prop('PlanTreatmentList', ['items', 'highlightedItems', 'readonly', 'allowComplete', 'planStatus', 'planProfessionalId', 'doctorEditable', 'patientId']),
  PlanNotesTimeline: Prop('PlanNotesTimeline', ['planId', 'patientId', 'items', 'readonly']),
  UDropdownMenu: Prop('UDropdownMenu', ['items']),
  ConfirmPlanModal: true,
  ReopenPlanModal: true,
  ClosePlanModal: true,
  ReactivatePlanModal: true,
  ContactLogModal: true,
  ChangeInstallmentsModal: true,
  UncoveredDiagnosesStrip: true,
  UModal: defineComponent({
    props: { open: Boolean },
    template: '<div v-if="open"><slot name="body" /><slot name="footer" /></div>'
  })
}

function plan(status: string, items = 1) {
  return {
    id: 'plan-1',
    clinic_id: 'c',
    patient_id: 'p-1',
    plan_number: 'PLAN-2026-0001',
    title: null,
    status,
    budget_id: null,
    closed_at: null,
    closure_reason: null,
    assigned_professional_id: null,
    items: Array.from({ length: items }, (_, i) => ({ id: `item-${i}`, status: 'pending', sessions: [] }))
  }
}

async function mountAs(role: string, status: string, extra: Record<string, unknown> = {}) {
  granted.value = new Set(ROLES[role])
  const wrapper = await mountSuspended(PlanDetailView, {
    props: { plan: plan(status), patientId: 'p-1', standalone: true, ...extra } as never,
    global: { stubs }
  })
  await flushPromises()
  return wrapper
}

const labels = (w: Awaited<ReturnType<typeof mountAs>>) =>
  w.findAll('button').map(b => b.text())
const menuLabels = (w: Awaited<ReturnType<typeof mountAs>>) => {
  const menu = w.findComponent({ name: 'UDropdownMenu' })
  return menu.exists() ? (menu.props('items') as Array<{ label: string }>).map(i => i.label) : []
}
const listReadonly = (w: Awaited<ReturnType<typeof mountAs>>) =>
  w.findComponent({ name: 'PlanTreatmentList' }).props('readonly')

describe('PlanDetailView gates each action on its own permission (#1270)', () => {
  it('dentist gets every action on a draft plan', async () => {
    const w = await mountAs('dentist', 'draft')
    expect(labels(w)).toContain('treatmentPlans.actions.confirm')
    expect(menuLabels(w)).toContain('clinical.plans.cancelPlan')
    expect(listReadonly(w)).toBe(false)
    expect(w.findComponent({ name: 'OdontogramChart' }).props('mode')).toBe('planning')
  })

  it('hygienist (plans.read only) sees the plan read-only', async () => {
    const w = await mountAs('hygienist', 'draft')
    expect(labels(w)).not.toContain('treatmentPlans.actions.confirm')
    expect(menuLabels(w)).not.toContain('clinical.plans.cancelPlan')
    expect(listReadonly(w)).toBe(true)
    expect(w.findComponent({ name: 'PlanTreatmentList' }).props('doctorEditable')).toBe(false)
    expect(w.findComponent({ name: 'OdontogramChart' }).props('mode')).toBe('view-only')
  })

  it('assistant (plans.write) edits items but gets neither Confirm nor Cancel plan', async () => {
    const w = await mountAs('assistant', 'draft')
    expect(labels(w)).not.toContain('treatmentPlans.actions.confirm')
    expect(menuLabels(w)).not.toContain('clinical.plans.cancelPlan')
    expect(listReadonly(w)).toBe(false)
    // No odontogram.treatments.write: the chart cannot create treatments.
    expect(w.findComponent({ name: 'OdontogramChart' }).props('mode')).toBe('view-only')
  })

  it('receptionist edits, cancels and reactivates but cannot confirm', async () => {
    const draft = await mountAs('receptionist', 'draft')
    expect(labels(draft)).not.toContain('treatmentPlans.actions.confirm')
    expect(menuLabels(draft)).toContain('clinical.plans.cancelPlan')
    expect(listReadonly(draft)).toBe(false)

    const closed = await mountAs('receptionist', 'closed')
    expect(labels(closed)).toContain('treatmentPlans.actions.reactivate')
  })

  it('only roles with plans.reactivate see Reactivate', async () => {
    const w = await mountAs('assistant', 'closed')
    expect(labels(w)).not.toContain('treatmentPlans.actions.reactivate')
  })

  it('forwards the plan patient to the item list for the per-item slot ctx (#1272)', async () => {
    const w = await mountAs('hygienist', 'active')
    expect(w.findComponent({ name: 'PlanTreatmentList' }).props('patientId')).toBe('p-1')
  })

  it('an explicit readonly still hides every action, even for the dentist', async () => {
    const w = await mountAs('dentist', 'draft', { readonly: true })
    expect(labels(w)).not.toContain('treatmentPlans.actions.confirm')
    expect(menuLabels(w)).toEqual([])
    expect(listReadonly(w)).toBe(true)
    expect(w.findComponent({ name: 'OdontogramChart' }).props('mode')).toBe('view-only')
  })

  it('resets hoveredDiagnosisTooth when an uncovered diagnosis is added to a draft plan', async () => {
    granted.value = new Set(ROLES.dentist)
    const refetchTreatments = vi.fn(async () => {})
    const w = await mountSuspended(PlanDetailView, {
      props: { plan: plan('draft'), patientId: 'p-1', standalone: true } as never,
      global: {
        stubs: {
          ...stubs,
          OdontogramChart: defineComponent({
            name: 'OdontogramChart',
            props: ['mode', 'patientId', 'planId', 'planTitle', 'highlightedTeethProp', 'highlightedGlobalIds'],
            setup: (_, { expose }) => {
              expose({ refetchTreatments })
              return () => h('div', { 'data-stub': 'OdontogramChart' })
            }
          }),
          UncoveredDiagnosesStrip: Prop('UncoveredDiagnosesStrip', ['patientId', 'planId', 'planItems'])
        }
      }
    })
    await flushPromises()
    const strip = w.findComponent({ name: 'UncoveredDiagnosesStrip' })
    expect(strip.exists()).toBe(true)

    strip.vm.$emit('tooth-hover', 16)
    await flushPromises()
    expect(w.findComponent({ name: 'OdontogramChart' }).props('highlightedTeethProp')).toEqual([16])

    strip.vm.$emit('added')
    await flushPromises()
    expect(w.findComponent({ name: 'OdontogramChart' }).props('highlightedTeethProp')).toEqual([])
    expect(refetchTreatments).toHaveBeenCalledTimes(1)
  })
})

describe('patient file does not derive plan read-only from odontogram.write (#1270)', () => {
  it('ClinicalTab does not pass its odontogram readonly to the plans mode', async () => {
    granted.value = new Set(ROLES.assistant)
    const wrapper = await mountSuspended(ClinicalTab, {
      // The patient page passes readonly = !can(odontogram.write): true for the assistant.
      props: { patientId: 'p-1', readonly: true },
      global: {
        stubs: {
          ClinicalModeToggle: Prop('ClinicalModeToggle', ['modelValue']),
          HistoryMode: true,
          DiagnosisModeContainer: Prop('DiagnosisModeContainer', ['patientId', 'readonly']),
          PlansMode: Prop('PlansMode', ['patientId', 'initialPlanId', 'readonly']),
          AppointmentsMode: true,
          TreatmentPlanModal: true
        }
      }
    })
    await flushPromises()
    // Diagnosis keeps the odontogram gate.
    expect(wrapper.findComponent({ name: 'DiagnosisModeContainer' }).props('readonly')).toBe(true)
    wrapper.findComponent({ name: 'ClinicalModeToggle' }).vm.$emit('update:modelValue', 'plans')
    await flushPromises()
    expect(wrapper.findComponent({ name: 'PlansMode' }).props('readonly')).toBeFalsy()
  })
})

describe('planned treatments from the odontogram (#1658)', () => {
  const action = 'treatmentPlans.items.addFromChart'
  const rows = [
    { id: 't1', catalog_names: { en: 'Crown' }, scope: 'tooth', tooth_numbers: [16], price_snapshot: '120.00' },
    { id: 't2', catalog_names: { en: 'Splint' }, scope: 'global_arch', arch: 'upper', tooth_numbers: [], price_snapshot: '80.00' }
  ]

  it('hides the action for an empty list and skips the lookup on locked or read-only plans', async () => {
    expect((await mountAs('dentist', 'draft')).text()).not.toContain(action)
    get.mockClear().mockResolvedValue({ data: rows })
    const locked = { ...plan('pending'), budget_id: 'b1', budget: { status: 'sent' } }
    expect((await mountAs('dentist', 'pending', { plan: locked })).text()).not.toContain(action)
    expect((await mountAs('dentist', 'closed')).text()).not.toContain(action)
    expect((await mountAs('hygienist', 'draft')).text()).not.toContain(action)
    expect(get).not.toHaveBeenCalledWith(expect.stringContaining('unplanned-treatments'), expect.anything())
  })

  it('preselects all, posts just the checked ids and refreshes the plan and count', async () => {
    get.mockResolvedValue({ data: rows })
    const w = await mountAs('assistant', 'draft')
    expect(get).toHaveBeenCalledWith('/api/v1/treatment_plan/treatment-plans/patient/p-1/unplanned-treatments', expect.anything())
    const button = () => w.findAll('button').find(b => b.text().includes(action))!
    expect(button().text()).toContain('2')
    await button().trigger('click')
    const checks = w.findAll('[role="checkbox"]')
    expect(checks.map(c => c.attributes('aria-checked'))).toEqual(['true', 'true'])
    expect(w.text()).toContain('Crown')
    expect(w.text()).toContain('16')
    expect(w.text()).toContain('120')
    expect(w.text()).toContain('odontogram.globals.upperArch')
    await checks[0]!.trigger('click')
    await w.findAll('button').find(b => b.text().includes('treatmentPlans.items.addSelected'))!.trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith('/api/v1/treatment_plan/treatment-plans/plan-1/items/bulk', { treatment_ids: ['t2'] }, expect.anything())
    expect(w.emitted('updated')).toHaveLength(1)
    expect(button().text()).toContain('1')
  })
})
