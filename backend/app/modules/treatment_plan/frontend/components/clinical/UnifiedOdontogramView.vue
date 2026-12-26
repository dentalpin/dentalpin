<script setup lang="ts">
/**
 * Single odontogram: the dentist notes what the patient needs on the chart,
 * the lines go into the draft plan, and on the day the same pill is marked
 * performed. The chart only reports picks; all writes go through
 * useUnifiedOdontogram (queue, rollback, one draft plan).
 */
import { isSurfaceTreatment } from '~~/app/config/odontogramConstants'
import { PERMISSIONS } from '~~/app/config/permissions'
import type { PerformedTreatmentOptions, Surface, ToothTreatmentView, Treatment, TreatmentCreate } from '~~/app/types'
import ConfirmPlanModal from './modals/ConfirmPlanModal.vue'

// Writing is gated by odontogram.treatments.write + treatment_plan.plans.write
// (useUnifiedOdontogram.canPlan). The patient page's `odontogram.write` gate is
// about tooth conditions, which this view never edits, so `readonly` from the
// `patient.diagnosis.view` slot is intentionally unused here.
const props = defineProps<{
  patientId: string
  readonly?: boolean
}>()

const { t, locale } = useI18n()
const toast = useToast()
const { can } = usePermissions()
const { currentClinic } = useClinicState()
const { format: formatCurrency } = useCurrency()

const unified = useUnifiedOdontogram(currentClinic.value?.id ?? '', props.patientId)
const performedToast = usePerformedToast()
const chart = ref<{ refetchTreatments: () => Promise<unknown> } | null>(null)

// Context the notes panel expects (see DiagnosisMode): a note can attach to the
// selected tooth or to any treatment of the patient.
const treatmentsToothById = computed<Record<string, number[]>>(() => {
  const map: Record<string, number[]> = {}
  for (const row of unified.treatments.value) {
    const teeth = (row.teeth || [])
      .map(entry => entry.tooth_number)
      .filter((n): n is number => typeof n === 'number')
    if (row.id && teeth.length) map[row.id] = teeth
  }
  return map
})
const notesCtx = computed(() => ({
  patientId: props.patientId,
  selectedTooth: selected.value?.teeth?.[0]?.tooth_number ?? null,
  sessionTreatmentIds: [] as string[],
  treatmentsToothById: treatmentsToothById.value,
  onTeethHover: () => {}
}))

const intent = ref<'plan' | 'existing' | 'diagnosis'>('diagnosis')
const selectedId = ref<string | null>(null)
const faces = ref<Surface[]>([])
const showPerformModal = ref(false)
const removeLooseId = ref<string | null>(null)
const removeLooseActions = ref<HTMLElement | null>(null)
const performedOptions = ref<PerformedTreatmentOptions | null>(null)
const performedSelectOpen = ref(false)
// In-memory only, tied to the active patient visit; cleared on patient change or unmount.
const rememberedPerformer = ref<{ patientId: string, professionalId: string } | null>(null)
const errorMessage = ref<string | null>(null)
const ALL_FACES: Surface[] = ['M', 'D', 'O', 'V', 'L']

const activeRememberedPerformer = computed(() =>
  rememberedPerformer.value?.patientId === props.patientId
    ? rememberedPerformer.value.professionalId
    : null
)

const selected = computed<Treatment | null>(() =>
  unified.treatments.value.find(row => row.id === selectedId.value) ?? null
)
const selectedIsPlanned = computed(() => selected.value?.status === 'planned')
const selectedIsSurface = computed(() => {
  const row = selected.value
  return !!row && row.scope === 'tooth' && isSurfaceTreatment(row.clinical_type)
})
const selectedPerformDraft = computed<TreatmentCreate | null>(() => {
  const row = selected.value
  if (!row || row.status !== 'planned' || !row.catalog_item_id) return null
  return {
    catalog_item_id: row.catalog_item_id,
    clinical_type: row.clinical_type,
    scope: row.scope,
    arch: row.arch ?? undefined,
    tooth_numbers: row.teeth.map(entry => entry.tooth_number),
    surfaces: row.teeth[0]?.surfaces?.length ? [...row.teeth[0].surfaces] : undefined,
    status: 'planned'
  }
})
const selectedPerformQuote = computed(() => {
  const row = selected.value
  if (!row || row.status !== 'planned' || !row.catalog_item_id) return null
  return {
    price: row.price_snapshot != null ? String(row.price_snapshot) : null,
    catalog_names: row.catalog_item?.names ?? null
  }
})

watch(showPerformModal, (open) => {
  if (!open) {
    performedOptions.value = null
    performedSelectOpen.value = false
  }
})

watch(() => props.patientId, () => {
  rememberedPerformer.value = null
  showPerformModal.value = false
  performedOptions.value = null
  performedSelectOpen.value = false
  removeLooseId.value = null
})

function linesOf(plan: { items: { id: string, status: string, treatment_id: string }[] } | null) {
  if (!plan) return []
  return plan.items
    .filter(item => item.status !== 'cancelled')
    .map(item => ({ item, treatment: unified.treatments.value.find(r => r.id === item.treatment_id) }))
    .filter((line): line is { item: typeof line.item, treatment: Treatment } => !!line.treatment)
}

// Two plans can be on screen: the confirmed one (it owns the quote) and a new draft
// for what is noted afterwards. Only the draft is editable here.
const sections = computed(() => {
  const draft = unified.activePlan.value
  return [
    ...unified.quotedPlans.value.map(plan => ({
      key: `confirmed-${plan.id}`, plan, editable: false, lines: linesOf(plan)
    })),
    ...(draft ? [{ key: 'draft', plan: draft, editable: true, lines: linesOf(draft) }] : [])
  ]
    .map(sec => ({
      ...sec,
      total: sec.lines.reduce((sum, line) => sum + Number(line.treatment.price_snapshot ?? 0), 0)
    }))
})
const lines = computed(() => sections.value.flatMap(sec => sec.lines))

// Saved treatments that are in none of the plans on screen (recorded as «Ya lo tenía», or
// planned but without a plan). Findings live in the diagnosis list; imported history is in
// «Histórico». Nothing else may be left without a list.
const { isFinding } = useTreatmentKind()
const outsidePlans = computed(() => {
  const inPlans = new Set(lines.value.map(line => line.treatment.id))
  return unified.treatments.value.filter(row =>
    !inPlans.has(row.id) && !isFinding(row) && row.source_module !== 'migration_import'
  )
})
const outsideExisting = computed(() => outsidePlans.value.filter(row => row.status === 'existing'))
const outsidePlanned = computed(() => outsidePlans.value.filter(row => row.status === 'planned'))
const selectedEditable = computed(() =>
  sections.value.some(sec => sec.editable && sec.lines.some(line => line.treatment.id === selectedId.value))
)
const selectedIsLoose = computed(() => outsidePlans.value.some(row => row.id === selectedId.value))
const selectedLooseRemovable = computed(() => {
  const row = selected.value
  return selectedIsLoose.value && row?.status === 'planned' && !row.budget_item_id
})

function focusCancelRemoveLoose(event: Event) {
  event.preventDefault()
  removeLooseActions.value?.querySelector('button')?.focus()
}

function label(row: Treatment) {
  const names = row.catalog_item?.names
  const name = names?.[locale.value] || names?.es || names?.en
  const base = name || t(`odontogram.treatments.types.${row.clinical_type}`, row.clinical_type)
  const tooth = row.teeth[0]
  const where = tooth ? `${tooth.tooth_number}${tooth.surfaces?.length ? ' ' + tooth.surfaces.join('') : ''}` : ''
  return where ? `${base} · ${where}` : base
}

async function refreshChart() {
  await chart.value?.refetchTreatments()
}

function report(result: { ok: boolean, error?: { message: string } }) {
  if (result.ok) {
    errorMessage.value = null
    return true
  }
  errorMessage.value = result.error?.message ?? t('errors.updateFailed')
  return false
}

async function handleApply(pick: {
  catalogItemId: string | null
  clinicalType: Treatment['clinical_type'] | null
  tooth: number
  surfaces: Surface[]
}) {
  if (intent.value === 'existing') {
    const ok = report(await unified.markExisting(pick, pick.tooth, pick.surfaces))
    if (ok) toast.add({ title: t('treatmentPlans.unifiedOdontogram.added'), color: 'success' })
  } else {
    if (!pick.catalogItemId) {
      errorMessage.value = t('errors.updateFailed')
      return
    }
    const ok = report(await unified.addLine(pick.catalogItemId, pick.tooth, pick.surfaces))
    if (ok) toast.add({ title: t('treatmentPlans.unifiedOdontogram.added'), color: 'success' })
  }
  await refreshChart()
}

function handleSelect(view: ToothTreatmentView) {
  selectedId.value = view.treatment_id
  faces.value = [...(view.surfaces ?? [])]
  showPerformModal.value = false
}

function toggleFace(face: Surface) {
  faces.value = faces.value.includes(face)
    ? faces.value.filter(f => f !== face)
    : [...faces.value, face]
}

async function saveFaces() {
  if (!selectedId.value) return
  const result = await unified.changeSurfaces(selectedId.value, faces.value)
  if (report(result) && result.ok) selectedId.value = result.data.id
  await refreshChart()
}

async function removeSelected(id = selectedId.value) {
  if (!id) return
  report(await unified.removeLine(id))
  if (selectedId.value === id) selectedId.value = null
  await refreshChart()
}

async function confirmRemoveLoose() {
  const id = removeLooseId.value
  if (!id || unified.busy.value) return
  if (report(await unified.removeLoose(id))) {
    removeLooseId.value = null
    if (selectedId.value === id) selectedId.value = null
    await refreshChart()
  }
}

async function perform() {
  if (!selected.value || !performedOptions.value?.performedBy || unified.busy.value) return
  const { performedBy, price, manualProfessional } = performedOptions.value
  const current = selected.value
  const result = await unified.markPerformed(current.id, performedBy, { price })
  if (report(result) && result.ok) {
    if (manualProfessional) {
      rememberedPerformer.value = {
        patientId: props.patientId,
        professionalId: performedBy
      }
    }
    performedToast.show({
      title: label(current),
      patientId: props.patientId
    })
    showPerformModal.value = false
    selectedId.value = null
  }
  await refreshChart()
}

function handlePerformConfirmKeydown(e: KeyboardEvent) {
  if (!showPerformModal.value || !selectedPerformDraft.value) return
  if (e.defaultPrevented || e.isComposing) return
  if (e.key === 'Escape') {
    if (performedSelectOpen.value || unified.busy.value) return
    e.preventDefault()
    showPerformModal.value = false
    return
  }
  if (e.key !== 'Enter') return
  if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return
  if (performedSelectOpen.value || unified.busy.value || !performedOptions.value) return
  const target = e.target instanceof Element ? e.target : null
  if (
    target?.closest('button, a, textarea, [role="button"], [role="combobox"], [role="listbox"], [role="option"], [aria-expanded="true"]')
  ) {
    return
  }
  e.preventDefault()
  void perform()
}

async function reload() {
  errorMessage.value = null
  report(await unified.load())
  await refreshChart()
}

const pendingLines = computed(() =>
  sections.value.find(sec => sec.editable)?.lines.filter(l => l.treatment.status === 'planned').length ?? 0
)
const mayConfirm = computed(() => can(PERMISSIONS.treatmentPlans.confirm))
const showConfirmModal = ref(false)

async function confirmPlan() {
  const ok = report(await unified.confirmPlan())
  showConfirmModal.value = false
  if (ok) toast.add({ title: t('treatmentPlans.unifiedOdontogram.confirmedToast'), color: 'success' })
}

async function presentBudget(planId: string) {
  const ok = report(await unified.presentBudget(planId))
  if (ok) toast.add({ title: t('treatmentPlans.unifiedOdontogram.presented'), color: 'success' })
}

onMounted(async () => {
  window.addEventListener('keydown', handlePerformConfirmKeydown)
  report(await unified.load())
})

onUnmounted(() => {
  rememberedPerformer.value = null
  window.removeEventListener('keydown', handlePerformConfirmKeydown)
})

// Back from the diagnosis screen: conditions saved there are patient treatments too.
watch(intent, async (value, previous) => {
  if (previous === 'diagnosis' && value !== 'diagnosis') report(await unified.load())
})
</script>

<template>
  <div
    class="unified-odontogram space-y-3"
    data-testid="unified-odontogram"
  >
    <div class="flex flex-wrap items-center gap-2">
      <UButton
        :variant="intent === 'diagnosis' ? 'solid' : 'outline'"
        color="neutral"
        size="sm"
        data-testid="intent-diagnosis"
        @click="intent = 'diagnosis'"
      >
        {{ t('treatmentPlans.unifiedOdontogram.intentDiagnosis') }}
      </UButton>
      <template v-if="unified.canPlan.value">
        <UButton
          :variant="intent === 'existing' ? 'solid' : 'outline'"
          color="neutral"
          size="sm"
          data-testid="intent-existing"
          @click="intent = 'existing'"
        >
          {{ t('treatmentPlans.unifiedOdontogram.intentExisting') }}
        </UButton>
        <UButton
          :variant="intent === 'plan' ? 'solid' : 'outline'"
          size="sm"
          data-testid="intent-plan"
          @click="intent = 'plan'"
        >
          {{ t('treatmentPlans.unifiedOdontogram.intentPlan') }}
        </UButton>
      </template>
      <UIcon
        v-if="unified.busy.value"
        name="i-lucide-loader-circle"
        class="animate-spin text-muted"
      />
    </div>
    <p
      v-if="intent === 'diagnosis' || !unified.canPlan.value"
      class="text-sm text-muted"
      data-testid="intent-hint"
    >
      {{ t(`treatmentPlans.unifiedOdontogram.hint.${intent}`) }}
    </p>

    <div class="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div class="space-y-3 min-w-0">
        <UAlert
          v-if="!unified.canPlan.value"
          color="neutral"
          variant="subtle"
          :title="t('treatmentPlans.unifiedOdontogram.noRights')"
        />

        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :title="errorMessage"
          data-testid="unified-error"
          :actions="[{ label: t('treatmentPlans.unifiedOdontogram.reload'), onClick: reload }]"
        />

        <!-- Conditions (caries, lesions...): the classic diagnosis screen, so they are saved the
             same way and never enter the plan or the budget. Its notes rail is hidden: the
             notes live in the right column for every mode. -->
        <DiagnosisModeContainer
          v-if="intent === 'diagnosis'"
          hide-sidebar
          findings-only
          :patient-id="patientId"
          @create-plan="intent = 'plan'"
          @continue-plan="intent = 'plan'"
        />
        <div
          v-else-if="unified.canPlan.value"
          class="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-md border-l-4 px-3 py-2 text-sm"
          :class="intent === 'plan' ? 'border-primary bg-primary/5' : 'border-amber-500 bg-amber-500/10'"
          :data-testid="`mode-banner-${intent}`"
        >
          <span class="font-medium">
            {{ t(`treatmentPlans.unifiedOdontogram.banner.${intent}`) }}
          </span>
          <span
            class="flex flex-wrap items-center gap-x-3 text-xs text-muted"
            data-testid="chart-legend"
          >
            <span class="inline-flex items-center gap-1">
              <i class="inline-block h-3 w-3 rounded-full bg-slate-400" />
              {{ t('treatmentPlans.unifiedOdontogram.legend.existing') }}
            </span>
            <span class="inline-flex items-center gap-1">
              <i class="inline-flex h-3 w-3 items-center justify-center rounded-full bg-slate-300 text-[8px] font-bold text-red-600">P</i>
              {{ t('treatmentPlans.unifiedOdontogram.legend.planned') }}
            </span>
            <span>{{ t('treatmentPlans.unifiedOdontogram.legend.finding') }}</span>
          </span>
        </div>
        <OdontogramChart
          v-if="intent !== 'diagnosis'"
          ref="chart"
          :patient-id="patientId"
          :mode="unified.canPlan.value ? 'unified' : 'view-only'"
          @unified-apply="handleApply"
          @unified-select="handleSelect"
        />
      </div>

      <aside class="space-y-3">
        <UCard>
          <template #header>
            <h3 class="font-semibold">
              {{ t('treatmentPlans.unifiedOdontogram.planLines') }}
            </h3>
          </template>

          <p
            v-if="!lines.length && !outsidePlanned.length && !outsideExisting.length"
            class="text-sm text-muted"
            data-testid="unified-empty"
          >
            {{ t('treatmentPlans.unifiedOdontogram.emptyPlan') }}
          </p>
          <div
            v-for="sec in sections"
            :key="sec.key"
            class="mb-3 last:mb-0"
            :data-testid="`unified-section-${sec.key}`"
          >
            <div class="flex items-center justify-between mb-1">
              <UBadge
                :color="sec.editable ? 'neutral' : 'primary'"
                variant="subtle"
              >
                {{ sec.editable
                  ? t('treatmentPlans.unifiedOdontogram.draftPlan')
                  : t('treatmentPlans.unifiedOdontogram.confirmedPlan') }}
              </UBadge>
              <span
                class="text-sm font-semibold tabular-nums"
                :data-testid="`unified-total-${sec.key}`"
              >
                {{ formatCurrency(sec.total) }}
              </span>
            </div>
            <ul class="divide-y divide-default">
              <li
                v-for="line in sec.lines"
                :key="line.item.id"
                class="flex items-center justify-between gap-2 py-2"
              >
                <button
                  type="button"
                  class="text-left text-sm flex-1 hover:underline"
                  :class="{ 'font-semibold': line.treatment.id === selectedId }"
                  @click="selectedId = line.treatment.id; faces = [...(line.treatment.teeth[0]?.surfaces ?? [])]; showPerformModal = false"
                >
                  {{ label(line.treatment) }}
                </button>
                <UBadge
                  v-if="line.treatment.status === 'existing'"
                  color="success"
                  variant="subtle"
                  size="sm"
                >
                  {{ t('treatmentPlans.unifiedOdontogram.done') }}
                </UBadge>
                <span class="text-sm tabular-nums">{{ formatCurrency(Number(line.treatment.price_snapshot ?? 0)) }}</span>
              </li>
            </ul>
          </div>
        </UCard>

        <UCard
          v-if="outsidePlans.length"
          data-testid="unified-outside"
        >
          <template #header>
            <h3 class="font-semibold">
              {{ t('treatmentPlans.unifiedOdontogram.outsideTitle') }}
            </h3>
          </template>
          <div
            v-for="group in [
              { key: 'existing', rows: outsideExisting, title: t('treatmentPlans.unifiedOdontogram.outsideExisting') },
              { key: 'planned', rows: outsidePlanned, title: t('treatmentPlans.unifiedOdontogram.outsidePlanned') }
            ].filter(entry => entry.rows.length)"
            :key="group.key"
            class="mb-2"
            :data-testid="`unified-outside-${group.key}`"
          >
            <div class="text-xs text-muted mb-1">
              {{ group.title }}
            </div>
            <ul class="divide-y divide-default">
              <li
                v-for="row in group.rows"
                :key="row.id"
                class="py-1"
              >
                <button
                  type="button"
                  class="text-left text-sm hover:underline"
                  :class="{ 'font-semibold': row.id === selectedId }"
                  @click="selectedId = row.id; faces = [...(row.teeth[0]?.surfaces ?? [])]; showPerformModal = false"
                >
                  {{ label(row) }}
                </button>
              </li>
            </ul>
          </div>
        </UCard>

        <UCard data-testid="unified-budget">
          <template #header>
            <h3 class="font-semibold">
              {{ t('treatmentPlans.unifiedOdontogram.budgetTitle') }}
            </h3>
          </template>

          <div class="space-y-3">
            <div
              v-if="unified.activePlan.value && pendingLines"
              class="space-y-2"
            >
              <UButton
                v-if="mayConfirm"
                block
                :disabled="unified.busy.value"
                data-testid="confirm-plan"
                @click="showConfirmModal = true"
              >
                {{ t('treatmentPlans.unifiedOdontogram.confirmPlan') }}
              </UButton>
              <p
                v-else
                class="text-sm text-muted"
                data-testid="confirm-waiting"
              >
                {{ t('treatmentPlans.unifiedOdontogram.confirmWaiting') }}
              </p>
            </div>

            <div
              v-for="plan in unified.quotedPlans.value.filter(row => row.budget)"
              :key="plan.id"
              class="space-y-2 rounded-md border border-default p-2"
              :data-testid="`quote-${plan.id}`"
            >
              <div class="flex items-center justify-between text-sm">
                <span class="font-medium">{{ plan.budget!.budget_number }}</span>
                <UBadge
                  color="neutral"
                  variant="subtle"
                >
                  {{ t(`budget.status.${plan.budget!.status}`) }}
                </UBadge>
              </div>
              <UButton
                v-if="plan.budget!.status === 'draft' && can(PERMISSIONS.budget.write)"
                block
                :disabled="unified.busy.value"
                data-testid="present-budget"
                @click="presentBudget(plan.id)"
              >
                {{ t('treatmentPlans.unifiedOdontogram.presentBudget') }}
              </UButton>
              <UButton
                v-if="plan.budget!.status === 'draft' && can(PERMISSIONS.budget.write)"
                block
                color="neutral"
                variant="outline"
                :to="`/budgets/${plan.budget!.id}`"
                data-testid="edit-amounts"
              >
                {{ t('treatmentPlans.unifiedOdontogram.editAmounts') }}
              </UButton>
              <UButton
                v-if="plan.budget!.status === 'sent' && can(PERMISSIONS.budget.acceptInClinic)"
                block
                color="success"
                :to="`/budgets/${plan.budget!.id}`"
                data-testid="accept-in-clinic"
              >
                {{ t('treatmentPlans.unifiedOdontogram.acceptInClinic') }}
              </UButton>
            </div>

            <UButton
              v-if="unified.quotedPlans.value.length && can(PERMISSIONS.payments.recordWrite)"
              block
              color="neutral"
              variant="outline"
              :to="`/patients/${patientId}?tab=administration&adminMode=payments`"
              data-testid="go-collect"
            >
              {{ t('treatmentPlans.unifiedOdontogram.goCollect') }}
            </UButton>
          </div>
        </UCard>

        <ConfirmPlanModal
          v-model:open="showConfirmModal"
          :plan-number="unified.activePlan.value?.plan_number"
          :item-count="pendingLines"
          :total-estimated="sections.find(sec => sec.editable)?.total ?? 0"
          :loading="unified.busy.value"
          @confirm="confirmPlan"
          @cancel="showConfirmModal = false"
        />

        <UCard
          v-if="selected"
          data-testid="unified-selected"
        >
          <template #header>
            <h3 class="font-semibold">
              {{ label(selected) }}
            </h3>
          </template>

          <p
            v-if="selectedIsLoose"
            class="text-sm text-muted"
            data-testid="loose-note"
          >
            {{ t('treatmentPlans.unifiedOdontogram.looseNote') }}
          </p>
          <p
            v-else-if="!selectedIsPlanned"
            class="text-sm text-muted"
          >
            {{ t('treatmentPlans.unifiedOdontogram.existingNote') }}
          </p>

          <div
            v-if="selectedIsPlanned && unified.canWriteTreatments.value"
            class="space-y-3"
          >
            <div v-if="selectedIsSurface && selectedEditable && unified.canPlan.value">
              <div class="mb-1 text-sm font-medium">
                {{ t('treatmentPlans.unifiedOdontogram.changeFaces') }}
              </div>
              <div class="flex gap-1">
                <UButton
                  v-for="face in ALL_FACES"
                  :key="face"
                  size="xs"
                  :variant="faces.includes(face) ? 'solid' : 'outline'"
                  color="neutral"
                  :data-testid="`face-${face}`"
                  @click="toggleFace(face)"
                >
                  {{ face }}
                </UButton>
                <UButton
                  size="xs"
                  :disabled="!faces.length || unified.busy.value"
                  data-testid="save-faces"
                  @click="saveFaces"
                >
                  {{ t('treatmentPlans.unifiedOdontogram.saveFaces') }}
                </UButton>
              </div>
            </div>

            <div v-if="selectedPerformDraft">
              <UButton
                size="sm"
                color="success"
                :disabled="unified.busy.value"
                data-testid="mark-performed"
                @click="showPerformModal = true"
              >
                {{ t('treatmentPlans.unifiedOdontogram.markPerformed') }}
              </UButton>
            </div>

            <p
              v-if="!selectedEditable && !selectedIsLoose"
              class="text-sm text-muted"
              data-testid="confirmed-line-note"
            >
              {{ t('treatmentPlans.unifiedOdontogram.confirmedLineNote') }}
            </p>
            <UButton
              v-if="selectedEditable && unified.canPlan.value"
              size="sm"
              color="error"
              variant="outline"
              :disabled="unified.busy.value"
              data-testid="remove-line"
              @click="removeSelected()"
            >
              {{ t('treatmentPlans.unifiedOdontogram.remove') }}
            </UButton>
          </div>
          <UButton
            v-if="selectedLooseRemovable && unified.enabled.value && unified.canWriteTreatments.value"
            class="mt-3"
            size="sm"
            color="error"
            variant="outline"
            :disabled="unified.busy.value"
            data-testid="remove-loose"
            @click="removeLooseId = selected.id"
          >
            {{ t('treatmentPlans.unifiedOdontogram.remove') }}
          </UButton>
        </UCard>

        <UModal
          :open="!!removeLooseId"
          :title="t('treatmentPlans.unifiedOdontogram.removeLooseTitle')"
          :description="t('treatmentPlans.unifiedOdontogram.removeLooseDescription')"
          :content="{ onOpenAutoFocus: focusCancelRemoveLoose }"
          :dismissible="!unified.busy.value"
          @update:open="!$event && !unified.busy.value && (removeLooseId = null)"
        >
          <template #footer>
            <div
              ref="removeLooseActions"
              class="flex w-full justify-end gap-2"
            >
              <UButton
                color="neutral"
                variant="ghost"
                :disabled="unified.busy.value"
                data-testid="cancel-remove-loose"
                @click="removeLooseId = null"
              >
                {{ t('common.cancel') }}
              </UButton>
              <UButton
                color="error"
                :loading="unified.busy.value"
                :disabled="unified.busy.value"
                data-testid="confirm-remove-loose"
                @click="confirmRemoveLoose"
              >
                {{ t('treatmentPlans.unifiedOdontogram.remove') }}
              </UButton>
            </div>
          </template>
        </UModal>

        <UModal
          :open="showPerformModal && !!selectedPerformDraft"
          :title="t('treatmentPlans.unifiedOdontogram.markPerformed')"
          :dismissible="!unified.busy.value"
          @update:open="!$event && !unified.busy.value && (showPerformModal = false)"
        >
          <template #body>
            <template v-if="selected && selectedPerformDraft">
              <p
                v-if="selectedPerformDraft.tooth_numbers?.length"
                class="mb-3 text-sm text-muted"
              >
                {{ t('odontogram.tooth') }} {{ selectedPerformDraft.tooth_numbers.join(', ') }}
              </p>
              <p
                v-else-if="selectedPerformDraft.arch"
                class="mb-3 text-sm text-muted"
              >
                {{ t(selectedPerformDraft.arch === 'upper' ? 'odontogram.globals.upperArch' : 'odontogram.globals.lowerArch') }}
              </p>
              <PerformedTreatmentFields
                v-model="performedOptions"
                v-model:select-open="performedSelectOpen"
                :patient-id="patientId"
                :treatment="selectedPerformDraft"
                :initial-quote="selectedPerformQuote"
                :remembered-professional-id="activeRememberedPerformer"
                :disabled="unified.busy.value"
              />
            </template>
          </template>
          <template #footer>
            <div class="flex w-full justify-end gap-2">
              <UButton
                variant="ghost"
                :disabled="unified.busy.value"
                :label="t('common.cancel')"
                @click="showPerformModal = false"
              />
              <UButton
                color="primary"
                variant="solid"
                :loading="unified.busy.value"
                :disabled="!performedOptions"
                :label="t('odontogram.performed.record')"
                data-testid="confirm-mark-performed"
                @click="perform"
              />
            </div>
          </template>
        </UModal>

        <!-- Clinical notes: same slot the classic diagnosis screen renders on its right rail. -->
        <div data-testid="unified-notes">
          <ModuleSlot
            name="odontogram.diagnosis.sidebar"
            :ctx="notesCtx"
          />
        </div>
      </aside>
    </div>
  </div>
</template>
