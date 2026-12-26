import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PlannedTreatmentSelector from '../../app/components/shared/PlannedTreatmentSelector.vue'
import { nextPendingSession } from '../../app/utils/planItemSessions'

// Which instalment/session "mark as performed" will complete next.

function session(sequence: number, status: string, amount: number | string, label: string | null) {
  return { id: `s${sequence}`, sequence, status, amount, label } as never
}

function instalments(done: number, count = 12, amount = 120) {
  return Array.from({ length: count }, (_, i) =>
    session(i + 1, i < done ? 'completed' : 'pending', amount, `Cuota ${i + 1}/${count}`))
}

describe('nextPendingSession', () => {
  it('points at the first pending instalment and keeps the whole total apart', () => {
    const info = nextPendingSession(instalments(2))
    expect(info).toMatchObject({ number: 3, total: 12, amount: 120, itemTotal: 1440, kind: 'instalment' })
  })

  it('ignores the order the sessions arrive in', () => {
    const info = nextPendingSession([...instalments(2)].reverse())
    expect(info?.number).toBe(3)
  })

  it('is null for a single session or when nothing is pending', () => {
    expect(nextPendingSession([session(1, 'pending', 80, null)])).toBeNull()
    expect(nextPendingSession(instalments(12))).toBeNull()
    expect(nextPendingSession(undefined)).toBeNull()
  })

  it('does not call stages instalments and uses the next stage amount', () => {
    const info = nextPendingSession([
      session(1, 'completed', '100.00', 'Preparación'),
      session(2, 'pending', '250.00', 'Colocación'),
      session(3, 'pending', '50.00', 'Revisión')
    ])
    expect(info).toMatchObject({
      number: 2, total: 3, amount: 250, itemTotal: 400, kind: 'session', stageLabel: 'Colocación'
    })
  })

  it('leaves cancelled sessions out of the total but not out of the numbering', () => {
    const sessions = instalments(0, 3, 100)
    sessions[0] = session(1, 'cancelled', 100, 'Cuota 1/3')
    expect(nextPendingSession(sessions)).toMatchObject({ number: 2, total: 3, itemTotal: 200 })
  })
})

// Layer composables (treatment_plan, catalog) are not resolvable in the unit-test
// Nuxt app, so they are stubbed as globals; the host `useApi` is faked for the prompt.
const { get, pending } = vi.hoisted(() => ({ get: vi.fn(), pending: { items: [] as unknown[] } }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
const setPending = {
  mockResolvedValue: (items: unknown[]) => { pending.items = items }
}
beforeEach(() => {
  vi.stubGlobal('useTreatmentPlans', () => ({
    fetchPatientPendingItems: async () => pending.items,
    completeItem: vi.fn()
  }))
  vi.stubGlobal('useCatalog', () => ({
    formatPrice: (value: number) => `€${Number(value).toFixed(2)}`
  }))
})
afterEach(() => vi.unstubAllGlobals())

function plannedItem(id: string, sessions: unknown[], price: string) {
  return {
    id,
    status: 'pending',
    treatment_plan: { id: 'p1', plan_number: 'PLAN-1', status: 'active' },
    treatment: { clinical_type: 'orthodontics', price_snapshot: price, teeth: [] },
    catalog_item: { id: 'c1', internal_code: 'MENS', names: { es: 'Mensualidad Invisalign' }, default_price: '120' },
    sessions
  }
}

describe('PlannedTreatmentSelector', () => {
  it('shows the next instalment and its amount, with the total as a small note', async () => {
    setPending.mockResolvedValue([plannedItem('i1', instalments(2), '1440.00')])
    const wrapper = await mountSuspended(PlannedTreatmentSelector, {
      props: { patientId: 'pat', modelValue: [plannedItem('i1', instalments(2), '1440.00')] as never }
    })
    await vi.waitFor(() => expect(wrapper.find('.animate-spin').exists()).toBe(false))
    const text = wrapper.text()
    expect(text).toMatch(/3 of 12/)
    expect(text).toMatch(/120\.00/)
    expect(text).toMatch(/1440\.00/)
  })

  it('borrows the sessions for an item rebuilt from an appointment (no sessions)', async () => {
    setPending.mockResolvedValue([plannedItem('i1', instalments(5), '1440.00')])
    const rebuilt = plannedItem('i1', [], '1440.00')
    delete (rebuilt as Record<string, unknown>).sessions
    const wrapper = await mountSuspended(PlannedTreatmentSelector, {
      props: { patientId: 'pat', modelValue: [rebuilt] as never }
    })
    await vi.waitFor(() => expect(wrapper.find('.animate-spin').exists()).toBe(false))
    expect(wrapper.text()).toMatch(/6 of 12/)
  })

  it('keeps the plain price for a one-session treatment', async () => {
    const single = plannedItem('i2', [session(1, 'pending', 80, null)], '80.00')
    setPending.mockResolvedValue([single])
    const wrapper = await mountSuspended(PlannedTreatmentSelector, {
      props: { patientId: 'pat', modelValue: [single] as never }
    })
    await vi.waitFor(() => expect(wrapper.find('.animate-spin').exists()).toBe(false))
    expect(wrapper.text()).not.toMatch(/\d+ of \d+/)
    expect(wrapper.text()).toMatch(/80\.00/)
  })
})

describe('MarkPerformedFollowupPrompt', () => {
  it('says which instalment will be marked and for how much', async () => {
    const { default: Prompt } = await import(
      '../../module_layers/treatment_plan/frontend/components/clinical/MarkPerformedFollowupPrompt.vue'
    )
    setPending.mockResolvedValue([plannedItem('i1', instalments(2), '1440.00')])
    get.mockImplementation(async (url: string) => {
      if (url.includes('/treatment-plans/')) return { data: { id: 'p1', items: pending.items } }
      // The professionals picker loads its own list.
      if (!url.includes('/appointments/')) return { data: [] }
      return {
        data: {
          professional_id: null,
          treatments: [{
            id: 'at1', planned_item_id: 'i1', plan_id: 'p1', planned_item_status: 'pending',
            completed_in_appointment: false, internal_code: 'MENS', names: { es: 'Mensualidad Invisalign' }
          }]
        }
      }
    })
    const wrapper = await mountSuspended(Prompt, { props: { appointment: { id: 'a1' } } })
    await vi.waitFor(() => expect(wrapper.text()).toMatch(/3 of 12/))
    expect(wrapper.text()).toMatch(/120\.00/)
  })
})
