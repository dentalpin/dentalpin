<script setup lang="ts">
import type {
  PlannedTreatmentItem,
  TreatmentPlan,
  TreatmentPlanCreate,
  TreatmentPlanUpdate
} from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'
import { getTreatmentDisplayName } from '~~/app/utils/treatmentView'
import {
  buildTherapeuticOptions,
  findUncoveredDiagnoses,
  hasAmbiguousRootCanalTie,
  isDefaultCheckedDiagnosis,
  pickDefaultTherapeuticOption,
  type DiagnosisEntry,
  type TherapeuticOption
} from '../../utils/diagnosisToPlan'

const props = defineProps<{
  modelValue: boolean
  plan?: TreatmentPlan | null
  patientId: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'saved', plan: TreatmentPlan): void
}>()

const { t, locale } = useI18n()
const toast = useToast()
const auth = useAuth()
const { can } = usePermissions()
const { createPlan, updatePlan, loading } = useTreatmentPlans()
const { treatments: patientTreatments, fetchTreatments: fetchPatientTreatments } = useTreatments()
const treatmentCatalog = useTreatmentCatalog()
const { planDiagnosisBatch } = useDiagnosisToPlan()
const { professionals, fetchProfessionals, getProfessionalFullName, getProfessionalById } = useProfessionals()

const isOpen = computed({
  get: () => props.modelValue,
  set: value => emit('update:modelValue', value)
})

const isEditing = computed(() => !!props.plan)

const form = ref<TreatmentPlanCreate | TreatmentPlanUpdate>({
  patient_id: props.patientId,
  title: '',
  assigned_professional_id: undefined,
  diagnosis_notes: '',
  internal_notes: ''
})

// Show/hide notes section
const showNotes = ref(false)

// Snapshot of the doctor at the moment the modal opened. Used to detect a
// real "doctor changed" submit so the cascade confirm only triggers once.
const originalProfessionalId = ref<string | null>(null)

// Cascade-confirm state — only relevant when editing.
const cascadeModalOpen = ref(false)
const cascadeCount = ref(0)
const cascadePreviousName = ref('')

// Diagnosis-to-plan batch selection state (only on new plan creation).
interface DiagnosisDraftRow {
  entry: DiagnosisEntry
  checked: boolean
  selectedOptionValue: string
  options: TherapeuticOption[]
}
const diagnosisRows = ref<DiagnosisDraftRow[]>([])
const convertingDiagnoses = ref(false)
const canImportDiagnoses = computed(() =>
  !isEditing.value
  && can(PERMISSIONS.treatmentPlans.write)
  && can(PERMISSIONS.odontogram.treatmentsWrite)
)
const selectedDiagnosisCount = computed(() =>
  diagnosisRows.value.filter(row => row.checked && row.selectedOptionValue).length
)

function buildDiagnosisRows(): void {
  const uncovered = findUncoveredDiagnoses(patientTreatments.value)
  diagnosisRows.value = uncovered.map((entry) => {
    const options = buildTherapeuticOptions(
      treatmentCatalog.treatments.value,
      entry.clinicalType,
      locale.value,
      t,
      entry.toothNumber
    )
    const defaultOpt = pickDefaultTherapeuticOption(options)
    const ambiguous = hasAmbiguousRootCanalTie(
      treatmentCatalog.treatments.value,
      entry.clinicalType,
      entry.toothNumber
    )
    return {
      entry,
      checked: isDefaultCheckedDiagnosis(entry.clinicalType) && defaultOpt !== null && !ambiguous,
      selectedOptionValue: defaultOpt?.value ?? '',
      options
    }
  })
}

function getDiagnosisRowLabel(entry: DiagnosisEntry): string {
  return getTreatmentDisplayName(
    { treatment_type: entry.clinicalType, catalog_item: entry.catalogItem },
    locale.value,
    t
  )
}

function toggleAllDiagnoses(checked: boolean): void {
  for (const row of diagnosisRows.value) {
    row.checked = checked && row.options.length > 0
  }
}

// Reset form when modal opens
watch(
  () => props.modelValue,
  async (open) => {
    diagnosisRows.value = []
    if (open) {
      const loaders: Promise<unknown>[] = [fetchProfessionals()]
      if (!props.plan && canImportDiagnoses.value) {
        loaders.push(
          fetchPatientTreatments(props.patientId),
          treatmentCatalog.fetchTreatments()
        )
      }
      await Promise.all(loaders)

      if (props.plan) {
        const planDetail = props.plan as TreatmentPlan & { diagnosis_notes?: string, internal_notes?: string }
        form.value = {
          title: props.plan.title || '',
          assigned_professional_id: props.plan.assigned_professional_id || undefined,
          diagnosis_notes: planDetail.diagnosis_notes || '',
          internal_notes: planDetail.internal_notes || ''
        }
        originalProfessionalId.value = props.plan.assigned_professional_id ?? null
        // Show notes section if there are existing notes
        showNotes.value = !!(planDetail.diagnosis_notes || planDetail.internal_notes)
        diagnosisRows.value = []
      } else {
        // Auto-select current user if they're a professional
        const currentUserId = auth.user.value?.id
        const isCurrentUserProfessional = professionals.value.some(p => p.id === currentUserId)

        form.value = {
          patient_id: props.patientId,
          title: '',
          assigned_professional_id: isCurrentUserProfessional ? currentUserId : undefined,
          diagnosis_notes: '',
          internal_notes: ''
        }
        originalProfessionalId.value = null
        showNotes.value = false
        if (canImportDiagnoses.value) {
          buildDiagnosisRows()
        } else {
          diagnosisRows.value = []
        }
      }
    }
  }
)

const professionalOptions = computed(() => {
  return professionals.value.map(p => ({
    label: `${p.first_name} ${p.last_name}`,
    value: p.id
  }))
})

function countMatchingPendingItems(): number {
  const detail = props.plan as (TreatmentPlan & { items?: PlannedTreatmentItem[] }) | null | undefined
  if (!detail || !detail.items || !originalProfessionalId.value) return 0
  return detail.items.filter(
    i => i.status === 'pending' && i.assigned_professional_id === originalProfessionalId.value
  ).length
}

async function performUpdate(reassignPending: boolean): Promise<void> {
  const payload: TreatmentPlanUpdate = {
    ...(form.value as TreatmentPlanUpdate),
    reassign_pending_items: reassignPending
  }
  const result = await updatePlan(props.plan!.id, payload)
  if (result) {
    emit('saved', result)
    isOpen.value = false
  }
}

async function handleSubmit() {
  if (isEditing.value && props.plan) {
    const newProfId = form.value.assigned_professional_id || null
    const doctorChanged
      = originalProfessionalId.value !== null
        && newProfId !== null
        && originalProfessionalId.value !== newProfId

    if (doctorChanged) {
      const count = countMatchingPendingItems()
      if (count > 0) {
        const prev = getProfessionalById(originalProfessionalId.value!)
        cascadeCount.value = count
        cascadePreviousName.value = prev
          ? getProfessionalFullName(prev)
          : ''
        cascadeModalOpen.value = true
        return
      }
    }

    await performUpdate(false)
    return
  }

  const result = await createPlan(form.value as TreatmentPlanCreate)
  if (result) {
    const selections = diagnosisRows.value
      .filter(row => row.checked && row.selectedOptionValue)
      .map((row) => {
        const option = row.options.find(o => o.value === row.selectedOptionValue)
        return option ? { entry: row.entry, option } : null
      })
      .filter((s): s is NonNullable<typeof s> => s !== null)

    if (selections.length > 0) {
      convertingDiagnoses.value = true
      try {
        const { added, failed } = await planDiagnosisBatch(
          props.patientId,
          result.id,
          selections
        )
        if (added > 0) {
          toast.add({
            title: t('treatmentPlans.modal.fromDiagnosis.addedToast', { count: added }, added),
            color: failed > 0 ? 'warning' : 'success'
          })
        }
      } finally {
        convertingDiagnoses.value = false
      }
    }

    emit('saved', result)
    isOpen.value = false
  }
}

async function confirmCascade(reassign: boolean) {
  cascadeModalOpen.value = false
  await performUpdate(reassign)
}

function closeModal() {
  isOpen.value = false
}
</script>

<template>
  <UModal
    v-model:open="isOpen"
    :ui="{ content: 'sm:max-w-lg' }"
  >
    <template #content>
      <UCard>
        <!-- Header -->
        <template #header>
          <div class="flex items-center justify-between">
            <div class="flex items-center gap-3">
              <div class="flex h-10 w-10 items-center justify-center rounded-lg bg-[var(--color-primary-soft)]">
                <UIcon
                  name="i-lucide-clipboard-list"
                  class="h-5 w-5 text-primary-accent"
                />
              </div>
              <div>
                <h2 class="text-h1 text-default text-default">
                  {{ isEditing ? t('treatmentPlans.edit') : t('treatmentPlans.create') }}
                </h2>
                <p class="text-sm text-muted">
                  {{ t('treatmentPlans.modal.subtitle') }}
                </p>
              </div>
            </div>
            <UButton
              variant="ghost"
              color="neutral"
              icon="i-lucide-x"
              :aria-label="t('common.close')"
              size="sm"
              @click="closeModal"
            />
          </div>
        </template>

        <!-- Body -->
        <div class="space-y-5">
          <form
            class="space-y-5"
            @submit.prevent="handleSubmit"
          >
            <!-- Main info section -->
            <div class="space-y-4">
              <!-- Title -->
              <UFormField :label="t('treatmentPlans.fields.title')">
                <UInput
                  v-model="form.title"
                  :placeholder="t('treatmentPlans.fields.titlePlaceholder')"
                  size="lg"
                  autofocus
                />
              </UFormField>

              <!-- Professional -->
              <UFormField :label="t('treatmentPlans.fields.assignedProfessional')">
                <USelect
                  v-model="form.assigned_professional_id"
                  :items="professionalOptions"
                  :placeholder="t('treatmentPlans.fields.selectProfessional')"
                  value-key="value"
                  size="lg"
                />
              </UFormField>
            </div>

            <!-- Convert uncovered diagnoses into initial plan items -->
            <div
              v-if="canImportDiagnoses && diagnosisRows.length > 0"
              class="border-t border-default pt-4 space-y-3"
              data-testid="modal-diagnosis-import"
            >
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <UIcon
                    name="i-lucide-stethoscope"
                    class="h-4 w-4 text-primary-accent"
                  />
                  <span class="text-sm font-medium text-default">
                    {{ t('treatmentPlans.modal.fromDiagnosis.title', { count: diagnosisRows.length }) }}
                  </span>
                </div>
                <div class="flex items-center gap-2 text-xs">
                  <button
                    type="button"
                    class="text-primary-accent hover:underline"
                    @click="toggleAllDiagnoses(selectedDiagnosisCount < diagnosisRows.length)"
                  >
                    {{
                      selectedDiagnosisCount < diagnosisRows.length
                        ? t('treatmentPlans.modal.fromDiagnosis.selectAll')
                        : t('treatmentPlans.modal.fromDiagnosis.clearAll')
                    }}
                  </button>
                </div>
              </div>
              <p class="text-xs text-muted">
                {{ t('treatmentPlans.modal.fromDiagnosis.subtitle') }}
              </p>

              <ul class="space-y-2 max-h-56 overflow-y-auto pr-1">
                <li
                  v-for="row in diagnosisRows"
                  :key="row.entry.key"
                  class="flex flex-col sm:flex-row sm:items-center gap-2 rounded-token-md border border-default px-2.5 py-2"
                >
                  <div class="flex items-center gap-2 flex-1 min-w-0">
                    <UCheckbox
                      v-model="row.checked"
                      :aria-label="getDiagnosisRowLabel(row.entry)"
                    />
                    <span
                      class="inline-flex items-center justify-center min-w-[2rem] h-6 px-1.5 rounded-token-sm text-caption font-semibold tnum bg-surface-muted text-default"
                    >
                      {{ row.entry.toothNumber }}
                    </span>
                    <div class="min-w-0 truncate text-sm text-default">
                      <span>{{ getDiagnosisRowLabel(row.entry) }}</span>
                      <span
                        v-if="row.entry.surfaces.length > 0"
                        class="ml-1 text-caption text-muted tnum"
                      >
                        ({{ row.entry.surfaces.join(', ') }})
                      </span>
                    </div>
                  </div>
                  <USelect
                    v-model="row.selectedOptionValue"
                    :items="row.options"
                    value-key="value"
                    label-key="label"
                    size="sm"
                    class="w-full sm:w-48 shrink-0"
                    :disabled="!row.checked"
                  />
                </li>
              </ul>
            </div>

            <!-- Notes section (collapsible) -->
            <div class="border-t border-default pt-4">
              <button
                type="button"
                class="flex w-full items-center justify-between text-sm font-medium text-muted hover:text-default dark:text-subtle dark:hover:text-white"
                @click="showNotes = !showNotes"
              >
                <span class="flex items-center gap-2">
                  <UIcon
                    name="i-lucide-file-text"
                    class="h-4 w-4"
                  />
                  {{ t('treatmentPlans.modal.additionalNotes') }}
                </span>
                <UIcon
                  :name="showNotes ? 'i-lucide-chevron-up' : 'i-lucide-chevron-down'"
                  class="h-4 w-4"
                />
              </button>

              <Transition
                enter-active-class="transition duration-200 ease-out"
                enter-from-class="opacity-0 -translate-y-2"
                enter-to-class="opacity-100 translate-y-0"
                leave-active-class="transition duration-150 ease-in"
                leave-from-class="opacity-100 translate-y-0"
                leave-to-class="opacity-0 -translate-y-2"
              >
                <div
                  v-show="showNotes"
                  class="mt-4 space-y-4"
                >
                  <UFormField :label="t('treatmentPlans.fields.diagnosisNotes')">
                    <UTextarea
                      v-model="form.diagnosis_notes"
                      :rows="2"
                      :placeholder="t('treatmentPlans.fields.diagnosisNotesPlaceholder')"
                    />
                  </UFormField>

                  <UFormField :label="t('treatmentPlans.fields.internalNotes')">
                    <UTextarea
                      v-model="form.internal_notes"
                      :rows="2"
                      :placeholder="t('treatmentPlans.fields.internalNotesPlaceholder')"
                    />
                  </UFormField>
                </div>
              </Transition>
            </div>
          </form>

          <!-- Quick info -->
          <div class="rounded-token-md alert-surface-info px-3 py-2">
            <div class="flex gap-2">
              <UIcon
                name="i-lucide-lightbulb"
                class="mt-0.5 h-4 w-4 flex-shrink-0 text-info-accent"
              />
              <p class="text-sm text-info">
                {{ t('treatmentPlans.modal.quickTip') }}
              </p>
            </div>
          </div>
        </div>

        <!-- Footer -->
        <template #footer>
          <div class="flex justify-end gap-3">
            <UButton
              variant="outline"
              color="neutral"
              @click="closeModal"
            >
              {{ t('actions.cancel') }}
            </UButton>
            <UButton
              :loading="loading || convertingDiagnoses"
              icon="i-lucide-plus"
              @click="handleSubmit"
            >
              {{
                isEditing
                  ? t('actions.save')
                  : selectedDiagnosisCount > 0
                    ? t('treatmentPlans.modal.fromDiagnosis.createWithCount', { count: selectedDiagnosisCount })
                    : t('treatmentPlans.modal.createButton')
              }}
            </UButton>
          </div>
        </template>
      </UCard>
    </template>
  </UModal>

  <UModal v-model:open="cascadeModalOpen">
    <template #content>
      <UCard>
        <template #header>
          <div class="flex items-center gap-3">
            <UIcon
              name="i-lucide-users"
              class="h-5 w-5 text-primary-accent"
            />
            <h2 class="text-h2">
              {{ t('treatmentPlans.items.cascadeReassign.title') }}
            </h2>
          </div>
        </template>

        <p class="text-sm text-default">
          {{
            t('treatmentPlans.items.cascadeReassign.body', {
              count: cascadeCount,
              previousName: cascadePreviousName
            })
          }}
        </p>

        <template #footer>
          <div class="flex justify-end gap-3">
            <UButton
              variant="outline"
              color="neutral"
              :loading="loading"
              @click="confirmCascade(false)"
            >
              {{ t('treatmentPlans.items.cascadeReassign.cancel') }}
            </UButton>
            <UButton
              :loading="loading"
              icon="i-lucide-users"
              @click="confirmCascade(true)"
            >
              {{ t('treatmentPlans.items.cascadeReassign.confirm') }}
            </UButton>
          </div>
        </template>
      </UCard>
    </template>
  </UModal>
</template>
