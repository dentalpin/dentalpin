import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, ref } from 'vue'
import UnifiedOdontogramView from '#module-layers/treatment_plan/frontend/components/clinical/UnifiedOdontogramView.vue'
import { useUnifiedOdontogram } from '#module-layers/treatment_plan/frontend/composables/useUnifiedOdontogram'
import { useTreatmentKind } from '#module-layers/odontogram/frontend/composables/useTreatmentKind'
import { useTreatmentCatalog } from '#module-layers/catalog/frontend/composables/useTreatmentCatalog'

const CLINIC = 'clinic-demo'
const PATIENT = 'patient-demo'
const plansPath = '/api/v1/treatment_plan/treatment-plans'
const treatmentsPath = `/api/v1/odontogram/patients/${PATIENT}/treatments`
const options = { query: { clinic_id: CLINIC }, errorToast: false }
const { get, post, patch, del, can, refetch } = vi.hoisted(() => ({
  get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn(), can: vi.fn(), refetch: vi.fn()
}))
mockNuxtImport('useApi', () => () => ({ get, post, patch, del }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('useCurrency', () => () => ({ format: (value: number) => `${value} €` }))
mockNuxtImport('useClinicState', () => () => ({ currentClinic: ref({ id: CLINIC }) }))
mockNuxtImport('usePermissions', () => () => ({ can }))
vi.stubGlobal('useUnifiedOdontogram', useUnifiedOdontogram)
vi.stubGlobal('useTreatmentKind', useTreatmentKind)
vi.stubGlobal('useTreatmentCatalog', useTreatmentCatalog)
vi.stubGlobal('usePerformedToast', () => ({ show: vi.fn() }))
afterAll(() => vi.unstubAllGlobals())

function treatment(id = 'loose-1', status = 'planned', budgetItemId: string | null = null) {
  return {
    id, status, budget_item_id: budgetItemId,
    clinical_type: 'filling_composite', scope: 'tooth', catalog_item_id: 'catalog-demo',
    catalog_item: { names: { en: `Demo ${id}` } },
    teeth: [{ tooth_number: 16, surfaces: ['O'] }], price_snapshot: '85.00'
  }
}

function setupApi(rows = [treatment()], planStatus?: 'draft' | 'pending' | 'active', enabled = true) {
  get.mockImplementation(async (url: string, config?: { query?: { status?: string | string[] } }) => {
    if (url === '/api/v1/treatment_plan/settings') return { data: { unified_odontogram_enabled: enabled } }
    if (url === treatmentsPath) return { data: rows, total: rows.length }
    if (url === plansPath) return { data: planStatus && config?.query?.status?.includes(planStatus) ? [{ id: 'plan-demo' }] : [] }
    if (url === `${plansPath}/plan-demo`) {
      return { data: {
        id: 'plan-demo', status: planStatus,
        items: [{ id: 'item-demo', treatment_id: rows[0]!.id, status: 'pending', sessions: [{ status: 'pending' }] }]
      } }
    }
    throw new Error(`Unexpected GET ${url}`)
  })
  del.mockResolvedValue(undefined)
}

const ChartStub = defineComponent({
  setup(_, { expose }) {
    expose({ refetchTreatments: refetch })
    return () => null
  }
})

let wrapper: Awaited<ReturnType<typeof mountSuspended>> | undefined
async function mountView() {
  wrapper = await mountSuspended(UnifiedOdontogramView, {
    attachTo: document.body,
    props: { patientId: PATIENT },
    global: { stubs: {
      DiagnosisModeContainer: true, ModuleSlot: true, ConfirmPlanModal: true,
      OdontogramChart: ChartStub, PerformedTreatmentFields: true
    } }
  })
  await flushPromises()
  return wrapper
}

function modalButton(testId: string) {
  return document.querySelector<HTMLButtonElement>(`[data-testid="${testId}"]`)!
}

beforeEach(() => {
  for (const mock of [get, post, patch, del, can, refetch]) mock.mockReset()
  can.mockReturnValue(true)
  refetch.mockResolvedValue(undefined)
})
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  document.body.innerHTML = ''
})

describe('UnifiedOdontogramView loose treatments', () => {
  it('shows the loose note and planned actions, deleting only after confirmation', async () => {
    setupApi()
    const view = await mountView()
    await view.find('[data-testid="intent-plan"]').trigger('click')
    await flushPromises()
    await view.find('[data-testid="unified-outside-planned"] button').trigger('click')
    expect(view.find('[data-testid="loose-note"]').text()).toContain('unifiedOdontogram.looseNote')
    expect(view.find('[data-testid="confirmed-line-note"]').exists()).toBe(false)
    expect(view.find('[data-testid="mark-performed"]').exists()).toBe(true)
    await view.find('[data-testid="remove-loose"]').trigger('click')
    await vi.waitFor(() => expect(modalButton('cancel-remove-loose')).toBeTruthy())
    expect(document.body.textContent).toContain('unifiedOdontogram.removeLooseDescription')
    expect(del).not.toHaveBeenCalled()
    await vi.waitFor(() => expect(document.activeElement).toBe(modalButton('cancel-remove-loose')))
    modalButton('confirm-remove-loose').click()
    await flushPromises()
    expect(del).toHaveBeenCalledExactlyOnceWith('/api/v1/odontogram/treatments/loose-1', options)
    expect(refetch).toHaveBeenCalledTimes(1)
    expect(view.find('[data-testid="unified-selected"]').exists()).toBe(false)
    expect(view.find('[data-testid="unified-outside-planned"]').exists()).toBe(false)
  })

  it('defaults to cancel and leaves the treatment untouched when cancelled', async () => {
    setupApi()
    const view = await mountView()
    await view.find('[data-testid="unified-outside-planned"] button').trigger('click')
    await view.find('[data-testid="remove-loose"]').trigger('click')
    await vi.waitFor(() => expect(document.activeElement).toBe(modalButton('cancel-remove-loose')))
    modalButton('cancel-remove-loose').click()
    await flushPromises()
    expect(del).not.toHaveBeenCalled()
    expect(view.find('[data-testid="unified-selected"]').exists()).toBe(true)
    expect(view.find('[data-testid="unified-outside-planned"] button').exists()).toBe(true)
    expect(refetch).not.toHaveBeenCalled()
  })

  it('shows only looseNote for existing work (performed is normalized to existing)', async () => {
    setupApi([treatment('existing-demo', 'performed')])
    const view = await mountView()
    await view.find('[data-testid="unified-outside-existing"] button').trigger('click')
    expect(view.find('[data-testid="loose-note"]').exists()).toBe(true)
    for (const id of ['confirmed-line-note', 'mark-performed', 'remove-loose', 'remove-line']) {
      expect(view.find(`[data-testid="${id}"]`).exists()).toBe(false)
    }
  })

  it('offers no removal for planned work with a budget line', async () => {
    setupApi([treatment('budget-demo', 'planned', 'budget-item-demo')])
    const view = await mountView()
    await view.find('[data-testid="unified-outside-planned"] button').trigger('click')
    expect(view.find('[data-testid="loose-note"]').exists()).toBe(true)
    expect(view.find('[data-testid="remove-loose"]').exists()).toBe(false)
  })

  it.each(['pending', 'active'] as const)('keeps the confirmed note and perform action without removal: %s plan', async (status) => {
    setupApi([treatment()], status)
    const view = await mountView()
    await view.find('[data-testid="unified-section-confirmed-plan-demo"] button').trigger('click')
    expect(view.find('[data-testid="confirmed-line-note"]').text()).toContain('unifiedOdontogram.confirmedLineNote')
    expect(view.find('[data-testid="loose-note"]').exists()).toBe(false)
    expect(view.find('[data-testid="mark-performed"]').exists()).toBe(true)
    expect(view.find('[data-testid="remove-line"]').exists()).toBe(false)
    expect(view.find('[data-testid="remove-loose"]').exists()).toBe(false)
  })

  it('keeps draft surface edits and removal through the plan', async () => {
    setupApi([treatment()], 'draft')
    const view = await mountView()
    await view.find('[data-testid="unified-section-draft"] button').trigger('click')
    expect(view.find('[data-testid="save-faces"]').exists()).toBe(true)
    expect(view.find('[data-testid="remove-line"]').exists()).toBe(true)
    expect(view.find('[data-testid="remove-loose"]').exists()).toBe(false)
  })

  it.each(['planned', 'performed'])('hides empty when there are two loose %s treatments', async (status) => {
    setupApi([treatment('demo-1', status), treatment('demo-2', status)])
    const view = await mountView()
    expect(view.find('[data-testid="unified-empty"]').exists()).toBe(false)
    expect(view.findAll('[data-testid="unified-outside"] li')).toHaveLength(2)
  })

  it('shows empty when there are no plan lines or loose treatments', async () => {
    setupApi([])
    const view = await mountView()
    expect(view.find('[data-testid="unified-empty"]').exists()).toBe(true)
  })

  it('hides removal without treatment write permission', async () => {
    can.mockImplementation((p: string) => p !== 'odontogram.treatments.write')
    setupApi()
    const view = await mountView()
    await view.find('[data-testid="unified-outside-planned"] button').trigger('click')
    expect(view.find('[data-testid="remove-loose"]').exists()).toBe(false)
  })
})

describe('useUnifiedOdontogram.removeLoose', () => {
  async function model() {
    const model = useUnifiedOdontogram(CLINIC, PATIENT)
    expect((await model.load()).ok).toBe(true)
    return model
  }

  it('deletes planned loose work with treatment write permission alone', async () => {
    can.mockImplementation((p: string) => p !== 'treatment_plan.plans.write')
    setupApi()
    const unified = await model()
    expect(await unified.removeLoose('loose-1')).toEqual({ ok: true, data: undefined })
    expect(del).toHaveBeenCalledExactlyOnceWith('/api/v1/odontogram/treatments/loose-1', options)
    expect(unified.treatments.value).toHaveLength(0)
  })

  it.each([
    [treatment('performed-demo', 'performed'), undefined],
    [treatment('budget-demo', 'planned', 'budget-item-demo'), undefined],
    [treatment('confirmed-demo'), 'pending'],
    [treatment('accepted-demo'), 'active'],
    [treatment('draft-demo'), 'draft']
  ] as const)('rejects performed/existing, budget-linked and plan treatments: %j %s', async (row, status) => {
    setupApi([row], status)
    const unified = await model()
    expect(await unified.removeLoose(row.id)).toMatchObject({ ok: false, error: { code: 'invalidLine' } })
    expect(del).not.toHaveBeenCalled()
  })

  it('rejects a missing treatment', async () => {
    setupApi()
    expect(await (await model()).removeLoose('missing')).toMatchObject({ ok: false, error: { code: 'invalidLine' } })
    expect(del).not.toHaveBeenCalled()
  })

  it('rejects a disabled feature', async () => {
    setupApi([], undefined, false)
    expect(await (await model()).removeLoose('loose-1')).toMatchObject({ ok: false, error: { code: 'readonly' } })
    expect(del).not.toHaveBeenCalled()
  })

  it('rejects missing treatment write permission', async () => {
    setupApi()
    const unified = await model()
    can.mockImplementation((p: string) => p !== 'odontogram.treatments.write')
    expect(await unified.removeLoose('loose-1')).toMatchObject({ ok: false, error: { code: 'readonly' } })
    expect(del).not.toHaveBeenCalled()
  })

  it('preserves the row and reports failure when DELETE fails', async () => {
    setupApi()
    const unified = await model()
    del.mockRejectedValueOnce({ statusCode: 403 })
    expect(await unified.removeLoose('loose-1')).toMatchObject({ ok: false, error: { code: 'removeItem' } })
    expect(unified.treatments.value).toHaveLength(1)
  })

  it('queues deletions and rechecks the row after preceding operations', async () => {
    setupApi()
    const unified = await model()
    let release!: () => void
    del.mockImplementationOnce(() => new Promise<void>((resolve) => {
      release = resolve
    }))
    const first = unified.removeLoose('loose-1')
    const second = unified.removeLoose('loose-1')
    await vi.waitFor(() => expect(del).toHaveBeenCalledTimes(1))
    expect(unified.busy.value).toBe(true)
    release()
    expect(await first).toMatchObject({ ok: true })
    expect(await second).toMatchObject({ ok: false, error: { code: 'invalidLine' } })
    expect(del).toHaveBeenCalledTimes(1)
    expect(unified.busy.value).toBe(false)
  })
})
