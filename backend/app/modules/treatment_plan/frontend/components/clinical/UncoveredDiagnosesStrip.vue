<script setup lang="ts">
/**
 * UncoveredDiagnosesStrip - Compact collapsible strip shown inside an
 * unlocked draft plan (``PlanDetailView``) listing diagnosed pathologies that
 * do not yet have a matching planned/completed treatment.
 *
 * Hovering a row highlights the tooth on the odontogram; clicking "+ Plan"
 * creates the planned treatment inheriting tooth & surfaces and attaches it
 * to the current plan.
 */
import type { PlannedTreatmentItem } from '~~/app/types'
import { getTreatmentDisplayName } from '~~/app/utils/treatmentView'
import {
  buildTherapeuticOptions,
  findUncoveredDiagnoses,
  pickDefaultTherapeuticOption,
  type DiagnosisEntry,
  type TherapeuticOption
} from '../../utils/diagnosisToPlan'

const props = defineProps<{
  patientId: string
  planId: string
  planItems: PlannedTreatmentItem[]
}>()

const emit = defineEmits<{
  'tooth-hover': [toothNumber: number | null]
  'added': []
}>()

const { t, locale } = useI18n()
const toast = useToast()
const { treatments: patientTreatments, fetchTreatments } = useTreatments()
const treatmentCatalog = useTreatmentCatalog()
const { planDiagnosisEntry } = useDiagnosisToPlan()

const collapsed = ref(false)
const addingKey = ref<string | null>(null)
const selectedOptionByKey = ref<Record<string, string>>({})

const uncoveredDiagnoses = computed<DiagnosisEntry[]>(() =>
  findUncoveredDiagnoses(patientTreatments.value, props.planItems)
)

const optionsByKey = computed<Record<string, TherapeuticOption[]>>(() => {
  const map: Record<string, TherapeuticOption[]> = {}
  for (const entry of uncoveredDiagnoses.value) {
    map[entry.key] = buildTherapeuticOptions(
      treatmentCatalog.treatments.value,
      entry.clinicalType,
      locale.value,
      t,
      entry.toothNumber
    )
  }
  return map
})

watch(
  uncoveredDiagnoses,
  (entries) => {
    const next: Record<string, string> = { ...selectedOptionByKey.value }
    for (const entry of entries) {
      const opts = optionsByKey.value[entry.key] ?? []
      if (!next[entry.key] || !opts.some(o => o.value === next[entry.key])) {
        const def = pickDefaultTherapeuticOption(opts)
        if (def) next[entry.key] = def.value
      }
    }
    selectedOptionByKey.value = next
  },
  { immediate: true }
)

async function loadData(): Promise<void> {
  const tasks: Promise<unknown>[] = [fetchTreatments(props.patientId)]
  if (!treatmentCatalog.initialized.value) {
    tasks.push(treatmentCatalog.fetchTreatments())
  }
  await Promise.all(tasks)
}

onMounted(loadData)

watch(() => props.patientId, loadData)

function getDiagnosisLabel(entry: DiagnosisEntry): string {
  return getTreatmentDisplayName(
    { treatment_type: entry.clinicalType, catalog_item: entry.catalogItem },
    locale.value,
    t
  )
}

async function handlePlanEntry(entry: DiagnosisEntry): Promise<void> {
  if (addingKey.value !== null) return
  const opts = optionsByKey.value[entry.key] ?? []
  const selectedVal = selectedOptionByKey.value[entry.key]
  const option = opts.find(o => o.value === selectedVal)
  if (!option) return

  addingKey.value = entry.key
  try {
    const item = await planDiagnosisEntry(
      props.patientId,
      props.planId,
      entry.toothNumber,
      entry.surfaces,
      option
    )
    if (item) {
      toast.add({
        title: t('clinical.plans.uncoveredDiagnoses.addedToast', {
          treatment: option.label,
          tooth: entry.toothNumber
        }),
        color: 'success'
      })
      await fetchTreatments(props.patientId)
      emit('added')
    }
  } finally {
    addingKey.value = null
  }
}

defineExpose({ refresh: loadData })
</script>

<template>
  <div
    v-if="uncoveredDiagnoses.length > 0"
    class="mb-4 rounded-token-md border border-default bg-surface-muted/40 p-3 space-y-2.5"
    data-testid="uncovered-diagnoses-strip"
  >
    <button
      type="button"
      class="w-full flex items-center justify-between gap-2 text-start"
      :aria-expanded="!collapsed"
      @click="collapsed = !collapsed"
    >
      <div class="flex items-center gap-2 min-w-0">
        <UIcon
          :name="collapsed ? 'i-lucide-chevron-right' : 'i-lucide-chevron-down'"
          class="w-4 h-4 text-subtle shrink-0"
        />
        <UIcon
          name="i-lucide-stethoscope"
          class="w-4 h-4 text-warning-accent shrink-0"
        />
        <span class="text-sm font-medium text-default truncate">
          {{ t('clinical.plans.uncoveredDiagnoses.title') }}
        </span>
      </div>
      <UBadge
        color="warning"
        variant="subtle"
        size="sm"
      >
        {{ uncoveredDiagnoses.length }}
      </UBadge>
    </button>

    <ul
      v-if="!collapsed"
      class="space-y-1.5"
    >
      <li
        v-for="entry in uncoveredDiagnoses"
        :key="entry.key"
        class="flex flex-wrap items-center gap-2 rounded-token-sm bg-default px-2 py-1.5 border border-default/60 hover:border-primary/50 transition-colors"
        data-testid="uncovered-diagnosis-row"
        @mouseenter="emit('tooth-hover', entry.toothNumber)"
        @mouseleave="emit('tooth-hover', null)"
      >
        <span
          class="inline-flex items-center justify-center min-w-[2rem] h-6 px-1.5 rounded-token-sm text-caption font-semibold tnum bg-surface-muted text-default shrink-0"
        >
          {{ entry.toothNumber }}
        </span>

        <div class="flex-1 min-w-[110px] truncate text-xs text-default">
          <span class="font-medium">{{ getDiagnosisLabel(entry) }}</span>
          <span
            v-if="entry.surfaces.length > 0"
            class="ml-1 text-muted tnum"
          >
            ({{ entry.surfaces.join(', ') }})
          </span>
        </div>

        <USelect
          v-model="selectedOptionByKey[entry.key]"
          :items="optionsByKey[entry.key] ?? []"
          value-key="value"
          label-key="label"
          size="xs"
          class="w-36 shrink-0"
        />

        <UButton
          size="xs"
          color="primary"
          variant="soft"
          icon="i-lucide-plus"
          :loading="addingKey === entry.key"
          :disabled="!selectedOptionByKey[entry.key] || addingKey !== null"
          data-testid="uncovered-diagnosis-add-btn"
          @click="handlePlanEntry(entry)"
        >
          {{ t('clinical.plans.uncoveredDiagnoses.addButton') }}
        </UButton>
      </li>
    </ul>
  </div>
</template>
