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

const intent = ref<'plan' | 'existing'>('plan')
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

const lines = computed(() => {
  // The draft while one is open; after confirming, the confirmed plan (the quote's lines).
  const plan = unified.activePlan.value ?? unified.quotedPlan.value
  if (!plan) return []
  return plan.items
    .filter(item => item.status !== 'cancelled')
    .map((item) => {
      const row = unified.treatments.value.find(r => r.id === item.treatment_id)
      return { item, treatment: row }
    })
    .filter((line): line is { item: typeof line.item, treatment: Treatment } => !!line.treatment)
})

const total = computed(() =>
  lines.value.reduce((sum, line) => sum + Number(line.treatment.price_snapshot ?? 0), 0)
)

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

const quoted = computed(() => unified.quotedPlan.value)
const budget = computed(() => quoted.value?.budget ?? null)
const pendingLines = computed(() => lines.value.filter(l => l.treatment.status === 'planned').length)
const mayConfirm = computed(() => can(PERMISSIONS.treatmentPlans.confirm))
const showConfirmModal = ref(false)

async function confirmPlan() {
  const ok = report(await unified.confirmPlan())
  showConfirmModal.value = false
  if (ok) toast.add({ title: t('treatmentPlans.unifiedOdontogram.confirmedToast'), color: 'success' })
}

async function presentBudget() {
  const ok = report(await unified.presentBudget())
  if (ok) toast.add({ title: t('treatmentPlans.unifiedOdontogram.presented'), color: 'success' })
}

onMounted(async () => {
  report(await unified.load())
})
</script>

<template>
  <div
    class="unified-odontogram grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]"
    data-testid="unified-odontogram"
  >
    <div class="space-y-3 min-w-0">
      <div
        v-if="unified.canPlan.value"
        class="flex flex-wrap items-center gap-2"
      >
        <UButton
          :variant="intent === 'plan' ? 'solid' : 'outline'"
          size="sm"
          data-testid="intent-plan"
          @click="intent = 'plan'"
        >
          {{ t('treatmentPlans.unifiedOdontogram.intentPlan') }}
        </UButton>
        <UButton
          :variant="intent === 'existing' ? 'solid' : 'outline'"
          color="neutral"
          size="sm"
          data-testid="intent-existing"
          @click="intent = 'existing'"
        >
          {{ t('treatmentPlans.unifiedOdontogram.intentExisting') }}
        </UButton>
        <UIcon
          v-if="unified.busy.value"
          name="i-lucide-loader-circle"
          class="animate-spin text-muted"
        />
      </div>
      <UAlert
        v-else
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

      <OdontogramChart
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
          <div class="flex items-center justify-between">
            <h3 class="font-semibold">
              {{ t('treatmentPlans.unifiedOdontogram.planLines') }}
            </h3>
            <UBadge
              v-if="unified.activePlan.value"
              color="neutral"
              variant="subtle"
            >
              {{ t('treatmentPlans.unifiedOdontogram.draftPlan') }}
            </UBadge>
            <UBadge
              v-else-if="unified.quotedPlan.value"
              color="primary"
              variant="subtle"
            >
              {{ t('treatmentPlans.unifiedOdontogram.confirmedPlan') }}
            </UBadge>
          </div>
        </template>

        <p
          v-if="!lines.length"
          class="text-sm text-muted"
          data-testid="unified-empty"
        >
          {{ t('treatmentPlans.unifiedOdontogram.emptyPlan') }}
        </p>
        <ul
          v-else
          class="divide-y divide-default"
        >
          <li
            v-for="line in lines"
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
        <template
          v-if="lines.length"
          #footer
        >
          <div class="flex justify-between font-semibold">
            <span>{{ t('treatmentPlans.unifiedOdontogram.total') }}</span>
            <span data-testid="unified-total">{{ formatCurrency(total) }}</span>
          </div>
        </template>
      </UCard>

      <UCard data-testid="unified-budget">
        <template #header>
          <div class="flex items-center justify-between">
            <h3 class="font-semibold">
              {{ t('treatmentPlans.unifiedOdontogram.budgetTitle') }}
            </h3>
            <UBadge
              v-if="budget"
              color="neutral"
              variant="subtle"
            >
              {{ budget.budget_number }} · {{ t(`budget.status.${budget.status}`) }}
            </UBadge>
          </div>
        </template>

        <div class="space-y-2">
          <template v-if="unified.activePlan.value && pendingLines">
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
          </template>

          <template v-if="budget">
            <UButton
              v-if="budget.status === 'draft' && can(PERMISSIONS.budget.write)"
              block
              :disabled="unified.busy.value"
              data-testid="present-budget"
              @click="presentBudget"
            >
              {{ t('treatmentPlans.unifiedOdontogram.presentBudget') }}
            </UButton>
            <UButton
              v-if="budget.status === 'draft' && can(PERMISSIONS.budget.write)"
              block
              color="neutral"
              variant="outline"
              :to="`/budgets/${budget.id}`"
              data-testid="edit-amounts"
            >
              {{ t('treatmentPlans.unifiedOdontogram.editAmounts') }}
            </UButton>
            <UButton
              v-if="budget.status === 'sent' && can(PERMISSIONS.budget.acceptInClinic)"
              block
              color="success"
              :to="`/budgets/${budget.id}`"
              data-testid="accept-in-clinic"
            >
              {{ t('treatmentPlans.unifiedOdontogram.acceptInClinic') }}
            </UButton>
            <UButton
              v-if="can(PERMISSIONS.payments.recordWrite)"
              block
              color="neutral"
              variant="outline"
              :to="`/patients/${patientId}?tab=administration&adminMode=payments`"
              data-testid="go-collect"
            >
              {{ t('treatmentPlans.unifiedOdontogram.goCollect') }}
            </UButton>
          </template>
        </div>
      </UCard>

      <ConfirmPlanModal
        v-model:open="showConfirmModal"
        :plan-number="unified.activePlan.value?.plan_number"
        :item-count="pendingLines"
        :total-estimated="total"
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
          v-if="!selectedIsPlanned"
          class="text-sm text-muted"
        >
          {{ t('treatmentPlans.unifiedOdontogram.existingNote') }}
        </p>

        <div
          v-else-if="unified.canPlan.value"
          class="space-y-3"
        >
          <div v-if="selectedIsSurface">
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

          <UButton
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
    </aside>
  </div>
</template>
