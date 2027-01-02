<script setup lang="ts">
export interface ConsentOverridesPayload {
  patient_id_document?: string | null
  patient_birth_date?: string | null
  patient_phone?: string | null
  professional_license?: string | null
  treatment_teeth?: string | null
}

type FieldName = keyof ConsentOverridesPayload

const props = defineProps<{
  missingVariables: string[]
  // Rows to show, stable while the server list shrinks as data is completed.
  // Defaults to ``missingVariables``.
  allVariables?: string[]
  canWritePatient: boolean
  busy?: boolean
  // The wizard saves each field when it loses focus and has its own buttons.
  hideActions?: boolean
}>()

const emit = defineEmits<{
  complete: [payload: { overrides: ConsentOverridesPayload, saveToPatient: boolean }]
  commit: [payload: { overrides: ConsentOverridesPayload, saveToPatient: boolean }]
  skip: []
  cancel: []
}>()

const { t } = useI18n()

const FIELDS: { name: FieldName, type?: string, maxlength: number }[] = [
  { name: 'patient_id_document', maxlength: 50 },
  { name: 'patient_birth_date', type: 'date', maxlength: 10 },
  { name: 'patient_phone', type: 'tel', maxlength: 20 },
  { name: 'professional_license', maxlength: 50 },
  { name: 'treatment_teeth', maxlength: 100 }
]
const PATIENT_FIELDS = new Set<string>(['patient_id_document', 'patient_birth_date', 'patient_phone'])

const form = reactive<Record<FieldName, string>>({
  patient_id_document: '',
  patient_birth_date: '',
  patient_phone: '',
  professional_license: '',
  treatment_teeth: ''
})

const saveToPatient = ref(true)

const shown = computed(() => {
  const rows = props.allVariables?.length ? props.allVariables : props.missingVariables
  return FIELDS.filter(field => rows.includes(field.name))
})

watch(
  () => props.allVariables?.length ? props.allVariables : props.missingVariables,
  () => {
    for (const field of FIELDS) form[field.name] = ''
    saveToPatient.value = true
  }
)

// A row is ready as soon as something is typed or the server no longer reports it
// missing: the state follows the keyboard, nothing needs pressing.
function isReady(name: FieldName): boolean {
  return form[name].trim().length > 0 || !props.missingVariables.includes(name)
}
const readyCount = computed(() => shown.value.filter(field => isReady(field.name)).length)

const hasPatientField = computed(() =>
  shown.value.some(field => PATIENT_FIELDS.has(field.name))
)

const hasAnyInput = computed(() =>
  shown.value.some(field => form[field.name].trim().length > 0)
)

function payload(options?: { saveToPatient?: boolean }) {
  const overrides: ConsentOverridesPayload = {}
  for (const field of shown.value) {
    const value = form[field.name].trim()
    if (value) {
      overrides[field.name] = value
    }
  }
  return {
    overrides,
    saveToPatient: options?.saveToPatient === false
      ? false
      : props.canWritePatient && hasPatientField.value && saveToPatient.value
  }
}

function submitComplete() {
  emit('complete', payload())
}

// Blur updates the draft preview only; persisting to the patient record waits
// for the explicit Continue button so the user can untick the box first.
function commitField() {
  if (hasAnyInput.value) emit('commit', payload({ saveToPatient: false }))
}

defineExpose({ payload })
</script>

<template>
  <div
    class="rounded-lg border border-warning/40 bg-warning/5 p-3.5 space-y-3"
    data-testid="consent-readiness-panel"
  >
    <div class="space-y-1">
      <div class="flex items-center justify-between gap-2">
        <div class="flex items-center gap-2 font-semibold text-sm text-warning">
          <UIcon
            name="i-lucide-alert-triangle"
            class="w-4 h-4 shrink-0"
          />
          <span>{{ t('documents.consent.beforeSigningTitle') }}</span>
        </div>
        <span
          class="text-xs font-medium"
          data-testid="consent-ready-count"
        >
          {{ t('documents.consent.readyCount', { done: readyCount, total: shown.length }) }}
        </span>
      </div>
      <p class="text-xs text-muted-foreground">
        {{ t('documents.consent.beforeSigningHelp') }}
      </p>
    </div>

    <div class="space-y-2.5">
      <div
        v-for="field in shown"
        :key="field.name"
        class="space-y-1"
        :data-testid="`missing-row-${field.name}`"
        :data-ready="isReady(field.name)"
      >
        <label class="flex items-center gap-1.5 text-xs font-medium">
          <UIcon
            :name="isReady(field.name) ? 'i-lucide-check-circle-2' : 'i-lucide-circle-alert'"
            :class="isReady(field.name) ? 'text-success' : 'text-warning'"
            class="w-4 h-4 shrink-0"
          />
          {{ t(`documents.consent.missingField.${field.name}`) }}
        </label>
        <UInput
          v-model="form[field.name]"
          :type="field.type"
          :maxlength="field.maxlength"
          autocomplete="off"
          class="w-full"
          :data-testid="`missing-input-${field.name}`"
          @blur="commitField"
        />
        <p
          v-if="field.name === 'professional_license'"
          class="text-xs text-muted-foreground"
        >
          {{ t('documents.consent.licenseSettingsHint') }}
        </p>
      </div>
    </div>

    <UCheckbox
      v-if="canWritePatient && hasPatientField"
      v-model="saveToPatient"
      :label="t('documents.consent.saveToPatient')"
      data-testid="consent-save-to-patient"
    />

    <div
      v-if="!hideActions"
      class="flex flex-wrap gap-2 pt-1"
    >
      <UButton
        size="sm"
        :disabled="busy || !hasAnyInput"
        data-testid="consent-complete-continue"
        @click="submitComplete"
      >
        {{ t('documents.consent.continue') }}
      </UButton>
      <UButton
        size="sm"
        color="warning"
        variant="outline"
        :disabled="busy"
        data-testid="consent-skip-missing"
        @click="emit('skip')"
      >
        {{ t('documents.consent.continueWithoutCompleting') }}
      </UButton>
      <UButton
        size="sm"
        variant="ghost"
        :disabled="busy"
        @click="emit('cancel')"
      >
        {{ t('common.cancel') }}
      </UButton>
    </div>
  </div>
</template>
