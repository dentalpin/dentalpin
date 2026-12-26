import { isSurfaceTreatment } from '~~/app/config/odontogramConstants'
import { PERMISSIONS } from '~~/app/config/permissions'
import type {
  ApiResponse,
  ClinicalType,
  PaginatedResponse,
  PerformedTreatmentOptions,
  PlannedTreatmentItem,
  PlannedTreatmentItemCreate,
  Surface,
  Treatment,
  TreatmentCreate,
  TreatmentPlan,
  TreatmentPlanDetail
} from '~~/app/types'

const plansPath = '/api/v1/treatment_plan/treatment-plans'
const odontogramPath = '/api/v1/odontogram'
const settingsPath = '/api/v1/treatment_plan/settings'
const patientQueues = new Map<string, Promise<void>>()

type TreatmentResponse = Omit<Treatment, 'status'> & { status: 'planned' | 'performed' }
type Settings = { unified_odontogram_enabled: boolean }
type ErrorCode = 'load' | 'readonly' | 'invalidLine' | 'createPlan' | 'createTreatment'
  | 'addItem' | 'removeItem' | 'perform' | 'rollback' | 'unverified' | 'confirm' | 'present'

interface Recovery {
  treatment: Treatment
  planId?: string
  itemId?: string
}

interface OperationError {
  code: ErrorCode
  message: string
  recovery?: Recovery
}

type Result<T> = { ok: true, data: T } | { ok: false, error: OperationError }

function normalize(treatment: TreatmentResponse): Treatment {
  return { ...treatment, status: treatment.status === 'performed' ? 'existing' : 'planned' }
}

function statusCode(error: unknown): number | undefined {
  return (error as { statusCode?: number } | null)?.statusCode
}

class UnverifiedRemoval extends Error {}

function ambiguous(error: unknown) {
  const status = statusCode(error)
  return !status || status >= 500 || status === 408
}

/** One instance per clinic and patient in the view. Instances share a mutation queue. */
export function useUnifiedOdontogram(clinicId: string, patientId: string) {
  const api = useApi()
  const { t } = useI18n()
  const { can } = usePermissions()
  const options = { query: { clinic_id: clinicId }, errorToast: false }
  const patientPath = `${odontogramPath}/patients/${patientId}`
  const key = `${clinicId}/${patientId}`
  const treatments = ref<Treatment[]>([])
  const activePlan = ref<TreatmentPlanDetail | null>(null)
  /** Newest confirmed plan (pending or active): the one that has the quote. */
  const quotedPlan = ref<TreatmentPlanDetail | null>(null)
  /** Every confirmed (pending or active) plan of the patient, newest first: each owns a quote. */
  const quotedPlans = ref<TreatmentPlanDetail[]>([])
  const enabled = ref(false)
  const pending = ref(0)
  const busy = computed(() => pending.value > 0)
  const canWriteTreatments = computed(() => can(PERMISSIONS.odontogram.treatmentsWrite))
  const canPlan = computed(() => canWriteTreatments.value && can(PERMISSIONS.treatmentPlans.write))

  function failure<T>(code: ErrorCode, recovery?: Recovery): Result<T> {
    const messages = {
      load: 'errors.loadFailed',
      readonly: 'common.forbidden',
      invalidLine: 'errors.updateFailed',
      createPlan: 'errors.createFailed',
      createTreatment: 'odontogram.messages.error',
      addItem: 'errors.createFailed',
      removeItem: 'errors.deleteFailed',
      perform: 'odontogram.messages.error',
      rollback: 'treatmentPlans.unifiedOdontogram.rollbackFailed',
      unverified: 'treatmentPlans.unifiedOdontogram.removeUnverified',
      confirm: 'errors.updateFailed',
      present: 'errors.updateFailed'
    }
    const message = recovery
      ? t(messages[code], {
          id: recovery.treatment.id,
          tooth: recovery.treatment.teeth[0]?.tooth_number ?? ''
        })
      : t(messages[code])
    return { ok: false, error: { code, message, recovery } }
  }

  function enqueue<T>(operation: () => Promise<Result<T>>): Promise<Result<T>> {
    pending.value++
    const result = (patientQueues.get(key) ?? Promise.resolve()).then(operation)
    const settled = result.then(() => undefined, () => undefined)
    patientQueues.set(key, settled)
    return result.finally(() => {
      pending.value--
      if (patientQueues.get(key) === settled) patientQueues.delete(key)
    })
  }

  async function getPlan(planId: string) {
    return (await api.get<ApiResponse<TreatmentPlanDetail>>(`${plansPath}/${planId}`, options)).data
  }

  async function loadDraft() {
    activePlan.value = null
    const { data } = await api.get<PaginatedResponse<TreatmentPlan>>(plansPath, {
      ...options,
      // The endpoint sorts by newest creation date first, and filters before paging.
      query: { ...options.query, patient_id: patientId, status: 'draft', page_size: 1 }
    })
    if (!data[0]) return null
    const plan = await getPlan(data[0].id)
    if (plan.status !== 'draft') throw new Error('Draft status changed while loading')
    activePlan.value = plan
    return activePlan.value
  }

  /**
   * Two tabs can both find no draft and both create one. Right after creating
   * ours, look again: if another draft exists and ours is still empty, drop ours
   * and use the other one. The newer empty draft always yields, so both tabs end
   * on the same plan. A failed check keeps ours: an extra draft is harmless.
   */
  async function settleDraft(created: TreatmentPlanDetail) {
    try {
      const { data } = await api.get<PaginatedResponse<TreatmentPlan>>(plansPath, {
        ...options,
        query: { ...options.query, patient_id: patientId, status: 'draft', page_size: 5 }
      })
      const others = data.filter(row => row.id !== created.id)
      const oldest = others[others.length - 1]
      if (!oldest) return created
      // Only the newer of two empty drafts yields; otherwise keep both.
      if (new Date(oldest.created_at) > new Date(created.created_at)) return created
      await api.del(`${plansPath}/${created.id}`, options)
      const existing = await getPlan(others[0]!.id)
      activePlan.value = existing
      return existing
    } catch {
      return created
    }
  }

  async function loadQuoted() {
    quotedPlan.value = null
    quotedPlans.value = []
    const { data } = await api.get<PaginatedResponse<TreatmentPlan>>(plansPath, {
      ...options,
      // An accepted plan is `active`: without it its lines would look loose, and removable.
      query: { ...options.query, patient_id: patientId, status: ['pending', 'active'], page_size: 20 }
    })
    quotedPlans.value = await Promise.all(data.map(row => getPlan(row.id)))
    quotedPlan.value = quotedPlans.value[0] ?? null
    return quotedPlan.value
  }

  async function loadTreatments() {
    if (!can(PERMISSIONS.odontogram.treatmentsRead)) {
      // The chart endpoint is available to read-only staff.
      const { data } = await api.get<ApiResponse<{ treatments: TreatmentResponse[] }>>(
        `${patientPath}/odontogram`, options
      )
      return data.treatments.map(normalize)
    }

    const rows: Treatment[] = []
    const pageSize = 100
    for (let page = 1; ; page++) {
      const { data, total } = await api.get<PaginatedResponse<TreatmentResponse>>(
        `${patientPath}/treatments`,
        { ...options, query: { ...options.query, page, page_size: pageSize } }
      )
      rows.push(...data.map(normalize))
      if (rows.length >= total || data.length < pageSize) return rows
    }
  }

  function load() {
    return enqueue(async (): Promise<Result<void>> => {
      enabled.value = false
      try {
        const { data } = await api.get<ApiResponse<Settings>>(settingsPath, options)
        enabled.value = data.unified_odontogram_enabled
        if (!enabled.value) return { ok: true, data: undefined }
        treatments.value = await loadTreatments()
        await loadDraft()
        await loadQuoted()
        return { ok: true, data: undefined }
      } catch {
        return failure('load')
      }
    })
  }

  async function createTreatment(
    payload: Omit<TreatmentCreate, 'status'> & { status: TreatmentResponse['status'] }
  ) {
    const { data } = await api.post<ApiResponse<TreatmentResponse>>(
      `${patientPath}/treatments`, payload, options
    )
    const treatment = normalize(data)
    treatments.value.push(treatment)
    return treatment
  }

  function forget(treatmentId: string) {
    treatments.value = treatments.value.filter(treatment => treatment.id !== treatmentId)
  }

  async function deleteTreatment(treatmentId: string) {
    try {
      await api.del(`${odontogramPath}/treatments/${treatmentId}`, options)
    } catch (error) {
      if (statusCode(error) !== 404) throw error
    }
    forget(treatmentId)
  }

  async function removeItem(plan: TreatmentPlanDetail, item: PlannedTreatmentItem) {
    try {
      await api.del(`${plansPath}/${plan.id}/items/${item.id}`, options)
    } catch (error) {
      if (!ambiguous(error) && statusCode(error) !== 404) throw error
      const current = await getPlan(plan.id).catch(() => {
        throw new UnverifiedRemoval()
      })
      if (current.items.some(row => row.id === item.id)) throw error
    }
    plan.items = plan.items.filter(row => row.id !== item.id)
    // The plan endpoint removes the associated planned treatment.
    forget(item.treatment_id)
  }

  async function attach(
    plan: TreatmentPlanDetail,
    treatment: Treatment,
    metadata?: Omit<PlannedTreatmentItemCreate, 'treatment_id'>
  ): Promise<Result<PlannedTreatmentItem>> {
    let item: PlannedTreatmentItem | undefined
    try {
      const { data } = await api.post<ApiResponse<PlannedTreatmentItem>>(
        `${plansPath}/${plan.id}/items`, { ...metadata, treatment_id: treatment.id }, options
      )
      item = data
    } catch (error) {
      // A lost response can hide a committed add. Check before deleting a treatment
      // that may now have an item and sessions.
      if (ambiguous(error) || statusCode(error) === 409) {
        try {
          const current = await getPlan(plan.id)
          item = current.items.find(row => row.treatment_id === treatment.id)
        } catch {
          return failure('rollback', { treatment, planId: plan.id })
        }
      }
    }

    if (item) {
      plan.items.push(item)
      return { ok: true, data: item }
    }
    try {
      await deleteTreatment(treatment.id)
      return failure('addItem')
    } catch {
      return failure('rollback', { treatment, planId: plan.id })
    }
  }

  function addLine(catalogItemId: string, tooth: number, surfaces: Surface[] = []) {
    return enqueue(async (): Promise<Result<Treatment>> => {
      if (!enabled.value || !canPlan.value) return failure('readonly')
      let plan: TreatmentPlanDetail | null
      try {
        plan = await loadDraft()
        if (!plan) {
          const { data } = await api.post<ApiResponse<TreatmentPlan>>(
            plansPath, { patient_id: patientId }, options
          )
          activePlan.value = { ...data, items: [] }
          plan = activePlan.value
          plan = await settleDraft(plan)
        }
      } catch {
        return failure('createPlan')
      }

      let treatment: Treatment
      try {
        treatment = await createTreatment({
          catalog_item_id: catalogItemId,
          tooth_numbers: [tooth],
          surfaces: [...new Set(surfaces)],
          status: 'planned'
        })
      } catch {
        return failure('createTreatment')
      }
      const result = await attach(plan, treatment)
      return result.ok ? { ok: true, data: treatment } : result
    })
  }

  async function editableLine(treatmentId: string) {
    const plan = await loadDraft()
    const item = plan?.items.find(row =>
      row.treatment_id === treatmentId
      && row.status === 'pending'
      && !row.sessions?.some(session => session.status !== 'pending')
    )
    const treatment = treatments.value.find(row => row.id === treatmentId && row.status === 'planned')
    return plan && item && treatment ? { plan, item, treatment } : null
  }

  function changeSurfaces(treatmentId: string, surfaces: Surface[]) {
    return enqueue(async (): Promise<Result<Treatment>> => {
      if (!enabled.value || !canPlan.value) return failure('readonly')
      const next = [...new Set(surfaces)]
      if (!next.length) return failure('invalidLine')
      let line
      try {
        line = await editableLine(treatmentId)
      } catch {
        return failure('load')
      }
      if (!line) return failure('invalidLine')
      const { plan, item, treatment } = line
      const tooth = treatment.teeth[0]
      const catalogItemId = treatment.catalog_item_id
      if (!tooth || !catalogItemId || treatment.scope !== 'tooth'
        || !isSurfaceTreatment(treatment.clinical_type)) {
        return failure('invalidLine')
      }
      if (tooth.surfaces?.length === next.length && next.every(face => tooth.surfaces?.includes(face))) {
        return { ok: true, data: treatment }
      }

      let replacement: Treatment
      try {
        replacement = await createTreatment({
          catalog_item_id: catalogItemId,
          tooth_numbers: [tooth.tooth_number],
          surfaces: next,
          notes: treatment.notes ?? undefined,
          status: 'planned'
        })
      } catch {
        return failure('createTreatment')
      }
      const added = await attach(plan, replacement, {
        sequence_order: item.sequence_order,
        assigned_professional_id: item.assigned_professional_id ?? null,
        notes: item.notes
      })
      if (!added.ok) return added

      try {
        await removeItem(plan, item)
        return { ok: true, data: replacement }
      } catch (error) {
        if (error instanceof UnverifiedRemoval) {
          return failure('unverified', { treatment: replacement, planId: plan.id, itemId: added.data.id })
        }
        try {
          await removeItem(plan, added.data)
          return failure('removeItem')
        } catch {
          return failure('rollback', { treatment: replacement, planId: plan.id, itemId: added.data.id })
        }
      }
    })
  }

  function removeLine(treatmentId: string) {
    return enqueue(async (): Promise<Result<void>> => {
      if (!enabled.value || !canPlan.value) return failure('readonly')
      let line
      try {
        line = await editableLine(treatmentId)
      } catch {
        return failure('load')
      }
      if (!line) return failure('invalidLine')
      try {
        await removeItem(line.plan, line.item)
        return { ok: true, data: undefined }
      } catch {
        return failure('removeItem')
      }
    })
  }

  function removeLoose(treatmentId: string) {
    return enqueue(async (): Promise<Result<void>> => {
      if (!enabled.value || !canWriteTreatments.value) return failure('readonly')
      const row = treatments.value.find(row => row.id === treatmentId)
      const inPlan = [activePlan.value, ...quotedPlans.value].some(plan =>
        plan?.items.some(item => item.treatment_id === treatmentId)
      )
      // The client also calls performed work "existing". Never delete it:
      // that could reverse a payments entry, even without a budget line.
      if (!row || row.status !== 'planned' || row.budget_item_id || inPlan) return failure('invalidLine')
      try {
        await deleteTreatment(treatmentId)
        return { ok: true, data: undefined }
      } catch {
        return failure('removeItem')
      }
    })
  }

  function markExisting(
    pick: ClinicalType | { clinicalType?: ClinicalType | null, catalogItemId?: string | null },
    tooth: number,
    surfaces: Surface[] = []
  ) {
    const target = typeof pick === 'string' ? { clinicalType: pick } : pick
    return enqueue(async (): Promise<Result<Treatment>> => {
      if (!enabled.value || !canWriteTreatments.value) return failure('readonly')
      try {
        if (!target.clinicalType && !target.catalogItemId) return failure('invalidLine')
        const treatment = await createTreatment({
          ...(target.catalogItemId ? { catalog_item_id: target.catalogItemId } : {}),
          ...(target.clinicalType ? { clinical_type: target.clinicalType } : {}),
          tooth_numbers: [tooth],
          surfaces: [...new Set(surfaces)],
          status: 'performed'
        })
        return { ok: true, data: treatment }
      } catch {
        return failure('createTreatment')
      }
    })
  }

  function markPerformed(
    treatmentId: string,
    professionalId: string,
    performOptions?: Pick<PerformedTreatmentOptions, 'price'>
  ) {
    return enqueue(async (): Promise<Result<Treatment>> => {
      if (!enabled.value || !canWriteTreatments.value) return failure('readonly')
      if (!professionalId || !treatments.value.some(row =>
        row.id === treatmentId && row.status === 'planned' && row.catalog_item_id
      )) return failure('invalidLine')

      try {
        // Use the existing perform action and its plan/ledger event handlers.
        const body: Record<string, unknown> = { performed_by: professionalId }
        if (performOptions?.price !== undefined) body.price = performOptions.price
        const { data } = await api.patch<ApiResponse<TreatmentResponse>>(
          `${odontogramPath}/treatments/${treatmentId}/perform`,
          body, options
        )
        const treatment = normalize(data)
        treatments.value = treatments.value.map(row => row.id === treatmentId ? treatment : row)
        await loadDraft().catch(() => undefined)
        await loadQuoted().catch(() => undefined)
        return { ok: true, data: treatment }
      } catch {
        return failure('perform')
      }
    })
  }

  /** The doctor closes the plan clinically (draft to pending); the server makes the draft quote. */
  function confirmPlan() {
    return enqueue(async (): Promise<Result<void>> => {
      if (!enabled.value || !can(PERMISSIONS.treatmentPlans.confirm)) return failure('readonly')
      try {
        const plan = await loadDraft()
        if (!plan || !plan.items.some(row => row.status === 'pending')) return failure('invalidLine')
        await api.post(`${plansPath}/${plan.id}/confirm`, undefined, options)
        await loadDraft()
        await loadQuoted()
        return { ok: true, data: undefined }
      } catch {
        return failure('confirm')
      }
    })
  }

  /** Reception hands the quote over (printed or by hand): mark it as sent, manual method. */
  function presentBudget(planId?: string) {
    return enqueue(async (): Promise<Result<void>> => {
      if (!enabled.value || !can(PERMISSIONS.budget.write)) return failure('readonly')
      try {
        await loadQuoted()
        const plan = planId ? quotedPlans.value.find(row => row.id === planId) : quotedPlan.value
        if (!plan?.budget_id || plan.budget?.status !== 'draft') return failure('invalidLine')
        const budgetId = plan.budget_id
        await api.post(
          `/api/v1/budget/budgets/${budgetId}/send`,
          { send_email: false, send_method: 'manual' },
          options
        )
        await loadQuoted()
        return { ok: true, data: undefined }
      } catch {
        return failure('present')
      }
    })
  }

  return {
    // Computed refs keep callers from assigning, without deep-readonly array types.
    treatments: computed(() => treatments.value),
    activePlan: computed(() => activePlan.value),
    quotedPlan: computed(() => quotedPlan.value),
    quotedPlans: computed(() => quotedPlans.value),
    enabled: readonly(enabled),
    busy,
    canPlan,
    canWriteTreatments,
    load,
    addLine,
    changeSurfaces,
    removeLine,
    removeLoose,
    markExisting,
    markPerformed,
    confirmPlan,
    presentBudget
  }
}
