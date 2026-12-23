<script setup lang="ts">
/**
 * Single odontogram: the dentist notes what the patient needs on the chart,
 * the lines go into the draft plan, and on the day the same pill is marked
 * performed. The chart only reports picks; all writes go through
 * useUnifiedOdontogram (queue, rollback, one draft plan).
 */
import { isSurfaceTreatment } from '~~/app/config/odontogramConstants'
import { PERMISSIONS } from '~~/app/config/permissions'
import type { Surface, ToothTreatmentView, Treatment } from '~~/app/types'
import type { QuoteInvoice } from '../../composables/useQuoteBilling'
import ConfirmPlanModal from './modals/ConfirmPlanModal.vue'

// Writing is gated by odontogram.treatments.write + treatment_plan.plans.write
// (useUnifiedOdontogram.canPlan). The patient page's `odontogram.write` gate is
// about tooth conditions, which this view never edits, so it is not used here.
const props = defineProps<{
  patientId: string
}>()

const { t, locale } = useI18n()
const toast = useToast()
const { can } = usePermissions()
const { currentClinic } = useClinicState()
const { format: formatCurrency } = useCurrency()

const unified = useUnifiedOdontogram(currentClinic.value?.id ?? '', props.patientId)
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

const quoteBilling = useQuoteBilling()
const collectTarget = ref<{ budgetId: string, number: string, pending: number } | null>(null)
const invoiceCollect = ref<QuoteInvoice | null>(null)
const showBudgetCollect = ref(false)
const showInvoiceCollect = ref(false)

const BILLABLE = ['accepted', 'completed']
const billableQuotes = computed(() =>
  unified.quotedPlans.value.filter(plan => plan.budget && BILLABLE.includes(plan.budget.status))
)
/** What is already done in this quote, to decide what to bill. */
function doneAmount(plan: Parameters<typeof linesOf>[0]) {
  return linesOf(plan)
    .filter(line => line.treatment.status === 'existing')
    .reduce((sum, line) => sum + Number(line.treatment.price_snapshot ?? 0), 0)
}
function billingOf(plan: { budget?: { id: string } | null }) {
  return plan.budget ? quoteBilling.byBudget.value[plan.budget.id] : undefined
}
function refreshBilling() {
  return quoteBilling.refresh(billableQuotes.value.map(plan => plan.budget!.id), props.patientId)
}
watch(billableQuotes, refreshBilling, { immediate: true })

function openBudgetCollect(plan: { budget?: { id: string, budget_number: string } | null }) {
  if (!plan.budget) return
  const billing = billingOf(plan)
  collectTarget.value = { budgetId: plan.budget.id, number: plan.budget.budget_number, pending: billing?.pending ?? 0 }
  showBudgetCollect.value = true
}
function openInvoiceCollect(invoice: QuoteInvoice | undefined) {
  if (!invoice) return
  invoiceCollect.value = invoice
  showInvoiceCollect.value = true
}
/** Invoices of the quote: all the live ones, never just the first. */
function invoicesOf(plan: { budget?: { id: string } | null }) {
  return billingOf(plan)?.invoices ?? []
}
function draftOf(plan: { budget?: { id: string } | null }) {
  return invoicesOf(plan).find(row => row.status === 'draft')
}
function collectableOf(plan: { budget?: { id: string } | null }) {
  return invoicesOf(plan).filter(row => row.status !== 'draft' && row.balanceDue > 0.005)
}
function owedOnInvoices(plan: { budget?: { id: string } | null }) {
  return collectableOf(plan).reduce((sum, row) => sum + row.balanceDue, 0)
}
/** Done work with budget lines not (fully) on a live invoice yet. By quantity, not by amount. */
function uninvoicedOf(plan: NonNullable<Parameters<typeof linesOf>[0]> & { budget?: { id: string } | null }) {
  const lines = billingOf(plan)?.lines ?? []
  const done = new Set(linesOf(plan).filter(line => line.treatment.status === 'existing').map(line => line.treatment.id))
  return lines.filter(row => row.treatmentId && done.has(row.treatmentId) && row.invoiced < row.quantity).length
}
function fullySettled(plan: NonNullable<Parameters<typeof linesOf>[0]> & { budget?: { id: string } | null }) {
  return invoicesOf(plan).length > 0 && !draftOf(plan) && !collectableOf(plan).length && uninvoicedOf(plan) === 0
}

const intent = ref<'plan' | 'existing' | 'diagnosis'>('diagnosis')
const selectedId = ref<string | null>(null)
const faces = ref<Surface[]>([])
const performer = ref<string | null>(null)
const errorMessage = ref<string | null>(null)
const ALL_FACES: Surface[] = ['M', 'D', 'O', 'V', 'L']

const selected = computed<Treatment | null>(() =>
  unified.treatments.value.find(row => row.id === selectedId.value) ?? null
)
const selectedIsPlanned = computed(() => selected.value?.status === 'planned')
const selectedIsSurface = computed(() => {
  const row = selected.value
  return !!row && row.scope === 'tooth' && isSurfaceTreatment(row.clinical_type)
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

// «Quitar» for what is in no plan and no budget line. A planned pill is always safe. A
// treatment already done is only offered when the patient's ledger shows no earned entry for
// it (a charge may hang from it); if that cannot be read, it is not offered. Manual invoice
// lines carry no treatment id, so that case cannot be checked from here.
const { fetchPatientLedger } = usePayments()
const looseState = ref<'no' | 'checking' | 'yes'>('no')
const showRemoveLoose = ref(false)
const selectedLoose = computed(() => {
  const row = selected.value
  return !!row && !row.budget_item_id && ['planned', 'existing'].includes(row.status)
    && outsidePlans.value.some(item => item.id === row.id)
})
const selectedInPlan = computed(() =>
  sections.value.some(sec => sec.lines.some(line => line.treatment.id === selectedId.value))
)
watch([selectedId, selectedLoose], async () => {
  looseState.value = 'no'
  const row = selected.value
  if (!row || !selectedLoose.value || !unified.canWriteTreatments.value) return
  if (row.status === 'planned') {
    looseState.value = 'yes'
    return
  }
  if (!can(PERMISSIONS.payments.recordRead)) return
  looseState.value = 'checking'
  const ledger = await fetchPatientLedger(props.patientId)
  if (selectedId.value !== row.id) return
  looseState.value = ledger && !ledger.timeline.some(entry => entry.treatment_id === row.id) ? 'yes' : 'no'
})
async function removeLooseSelected() {
  const id = selectedId.value
  showRemoveLoose.value = false
  if (!id) return
  if (report(await unified.removeLoose(id))) selectedId.value = null
  await refreshChart()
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
  performer.value = null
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

async function perform() {
  if (!selectedId.value || !performer.value) return
  const ok = report(await unified.markPerformed(selectedId.value, performer.value))
  if (ok) {
    toast.add({ title: t('treatmentPlans.unifiedOdontogram.performed'), color: 'success' })
    selectedId.value = null
  }
  await refreshChart()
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
  report(await unified.load())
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
            v-if="!sections.length || !lines.length"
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
                  @click="selectedId = line.treatment.id; faces = [...(line.treatment.teeth[0]?.surfaces ?? [])]; performer = null"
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
                  @click="selectedId = row.id; faces = [...(row.teeth[0]?.surfaces ?? [])]; performer = null"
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

            <UAlert
              v-if="billableQuotes.length && quoteBilling.onAccount.value > 0"
              color="info"
              variant="subtle"
              icon="i-lucide-wallet"
              :title="t('treatmentPlans.unifiedOdontogram.onAccountNotice', { amount: formatCurrency(quoteBilling.onAccount.value) })"
              :description="t('treatmentPlans.unifiedOdontogram.onAccountHint')"
              data-testid="on-account-notice"
              :actions="can(PERMISSIONS.payments.recordRead) ? [{ label: t('treatmentPlans.unifiedOdontogram.goCollect'), to: `/patients/${patientId}?tab=administration&adminMode=payments` }] : []"
            />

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

              <div
                v-if="BILLABLE.includes(plan.budget!.status)"
                class="space-y-2 border-t border-default pt-2"
                :data-testid="`billing-${plan.id}`"
              >
                <dl class="text-sm space-y-1">
                  <div class="flex justify-between">
                    <dt class="text-muted">
                      {{ t('treatmentPlans.unifiedOdontogram.billTotal') }}
                    </dt>
                    <dd class="tabular-nums">
                      {{ formatCurrency(plan.budget!.total) }}
                    </dd>
                  </div>
                  <div class="flex justify-between">
                    <dt class="text-muted">
                      {{ t('treatmentPlans.unifiedOdontogram.billDone') }}
                    </dt>
                    <dd
                      class="tabular-nums"
                      data-testid="bill-done"
                    >
                      {{ formatCurrency(doneAmount(plan)) }}
                    </dd>
                  </div>
                  <div
                    v-if="invoicesOf(plan).length"
                    class="flex justify-between"
                  >
                    <dt class="text-muted">
                      {{ t('treatmentPlans.unifiedOdontogram.billInvoice') }}
                    </dt>
                    <dd data-testid="bill-invoice">
                      {{ invoicesOf(plan).map(row => row.number ?? t('treatmentPlans.unifiedOdontogram.billDraftInvoice')).join(', ') }}
                      · {{ formatCurrency(owedOnInvoices(plan)) }}
                    </dd>
                  </div>
                  <div
                    v-else-if="billingOf(plan)?.invoices"
                    class="flex justify-between"
                  >
                    <dt class="text-muted">
                      {{ t('treatmentPlans.unifiedOdontogram.billCollected') }}
                    </dt>
                    <dd
                      class="tabular-nums"
                      data-testid="bill-collected"
                    >
                      {{ formatCurrency(billingOf(plan)?.collected ?? 0) }}
                    </dd>
                  </div>
                </dl>

                <!-- Done -> invoice -> collect on the invoice. Collecting on the budget is only for
                     money taken before there is an invoice. -->
                <UAlert
                  v-if="billingOf(plan) && !billingOf(plan)!.invoices"
                  color="warning"
                  variant="subtle"
                  :title="t(billingOf(plan)!.unknownReason === 'denied' ? 'treatmentPlans.unifiedOdontogram.billUnknownDenied' : 'treatmentPlans.unifiedOdontogram.billUnknown')"
                  data-testid="bill-unknown"
                >
                  <template
                    v-if="billingOf(plan)!.unknownReason === 'error'"
                    #actions
                  >
                    <UButton
                      size="xs"
                      color="neutral"
                      variant="outline"
                      data-testid="bill-retry"
                      @click="refreshBilling"
                    >
                      {{ t('treatmentPlans.unifiedOdontogram.billRetry') }}
                    </UButton>
                  </template>
                </UAlert>
                <template v-else-if="billingOf(plan)">
                  <UButton
                    v-if="draftOf(plan) && can(PERMISSIONS.billing.write)"
                    block
                    :to="`/invoices/${draftOf(plan)!.id}`"
                    data-testid="issue-invoice"
                  >
                    {{ t('treatmentPlans.unifiedOdontogram.issueInvoice') }}
                  </UButton>
                  <UButton
                    v-if="collectableOf(plan).length && can(PERMISSIONS.payments.recordWrite)"
                    block
                    data-testid="collect-invoice"
                    @click="openInvoiceCollect(collectableOf(plan)[0])"
                  >
                    {{ t('treatmentPlans.unifiedOdontogram.collectInvoice') }}
                  </UButton>
                  <UButton
                    v-if="!draftOf(plan) && uninvoicedOf(plan) > 0 && can(PERMISSIONS.billing.write)"
                    block
                    color="neutral"
                    :variant="collectableOf(plan).length ? 'outline' : 'solid'"
                    :to="`/invoices/from-budget/${plan.budget!.id}`"
                    data-testid="bill-invoice-btn"
                  >
                    {{ t('treatmentPlans.unifiedOdontogram.invoice') }}
                  </UButton>
                  <UButton
                    v-if="!invoicesOf(plan).length && billingOf(plan)!.pending > 0 && can(PERMISSIONS.payments.recordWrite)"
                    block
                    color="neutral"
                    :variant="doneAmount(plan) > 0 && can(PERMISSIONS.billing.write) ? 'outline' : 'solid'"
                    data-testid="collect-budget"
                    @click="openBudgetCollect(plan)"
                  >
                    {{ t('treatmentPlans.unifiedOdontogram.collectBudget') }}
                  </UButton>
                  <UBadge
                    v-if="fullySettled(plan)"
                    color="success"
                    variant="subtle"
                    data-testid="bill-paid"
                  >
                    {{ t('treatmentPlans.unifiedOdontogram.billPaid') }}
                  </UBadge>
                </template>
              </div>
            </div>

            <UButton
              v-if="unified.quotedPlans.value.length && !billableQuotes.length && can(PERMISSIONS.payments.recordWrite)"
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

        <BudgetCollectModal
          v-if="collectTarget"
          v-model:open="showBudgetCollect"
          :budget-id="collectTarget.budgetId"
          :budget-number="collectTarget.number"
          :patient-id="patientId"
          :pending-amount="collectTarget.pending"
          @created="refreshBilling"
        />
        <InvoiceCollectModal
          v-if="invoiceCollect"
          v-model:open="showInvoiceCollect"
          :invoice-id="invoiceCollect.id"
          :invoice-number="invoiceCollect.number"
          :balance-due="invoiceCollect.balanceDue"
          :total="invoiceCollect.total"
          @recorded="refreshBilling"
        />

        <ConfirmPlanModal
          v-model:open="showConfirmModal"
          :plan-number="unified.activePlan.value?.plan_number"
          :item-count="pendingLines"
          :total-estimated="sections.find(sec => sec.editable)?.total ?? 0"
          :loading="unified.busy.value"
          @confirm="confirmPlan"
          @cancel="showConfirmModal = false"
        />

        <UModal
          v-model:open="showRemoveLoose"
          :title="t('treatmentPlans.unifiedOdontogram.removeLooseTitle')"
          :description="selected ? t('treatmentPlans.unifiedOdontogram.removeLooseConfirm', { name: label(selected) }) : ''"
        >
          <template #footer>
            <div class="flex justify-end gap-2">
              <UButton
                color="neutral"
                variant="outline"
                data-testid="remove-loose-cancel"
                @click="showRemoveLoose = false"
              >
                {{ t('common.cancel') }}
              </UButton>
              <UButton
                color="error"
                :disabled="unified.busy.value"
                data-testid="remove-loose-confirm"
                @click="removeLooseSelected"
              >
                {{ t('treatmentPlans.unifiedOdontogram.remove') }}
              </UButton>
            </div>
          </template>
        </UModal>

        <UCard
          v-if="selected"
          data-testid="unified-selected"
        >
          <template #header>
            <h3 class="font-semibold">
              {{ label(selected) }}
            </h3>
          </template>

          <div
            v-if="!selectedIsPlanned"
            class="space-y-2"
          >
            <p
              class="text-sm text-muted"
              data-testid="existing-note"
            >
              {{ selectedInPlan
                ? t('treatmentPlans.unifiedOdontogram.performedInPlanNote')
                : looseState === 'yes'
                  ? t('treatmentPlans.unifiedOdontogram.existingNote')
                  : t('treatmentPlans.unifiedOdontogram.performedNoRemoveNote') }}
            </p>
            <UButton
              v-if="looseState === 'yes'"
              size="sm"
              color="error"
              variant="outline"
              :disabled="unified.busy.value"
              data-testid="remove-loose"
              @click="showRemoveLoose = true"
            >
              {{ t('treatmentPlans.unifiedOdontogram.remove') }}
            </UButton>
          </div>

          <div
            v-else-if="unified.canPlan.value"
            class="space-y-3"
          >
            <div v-if="selectedIsSurface && selectedEditable">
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

            <div>
              <div class="mb-1 text-sm font-medium">
                {{ t('treatmentPlans.unifiedOdontogram.performedBy') }}
              </div>
              <PerformedBySelect v-model="performer" />
              <UButton
                class="mt-2"
                size="sm"
                color="success"
                :disabled="!performer || unified.busy.value"
                data-testid="mark-performed"
                @click="perform"
              >
                {{ t('treatmentPlans.unifiedOdontogram.markPerformed') }}
              </UButton>
            </div>

            <p
              v-if="!selectedEditable"
              class="text-sm text-muted"
              data-testid="confirmed-line-note"
            >
              {{ selectedLoose
                ? t('treatmentPlans.unifiedOdontogram.looseNote')
                : t('treatmentPlans.unifiedOdontogram.confirmedLineNote') }}
            </p>
            <UButton
              v-if="!selectedEditable && looseState === 'yes'"
              size="sm"
              color="error"
              variant="outline"
              :disabled="unified.busy.value"
              data-testid="remove-loose"
              @click="showRemoveLoose = true"
            >
              {{ t('treatmentPlans.unifiedOdontogram.remove') }}
            </UButton>
            <UButton
              v-if="selectedEditable"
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
        </UCard>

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
