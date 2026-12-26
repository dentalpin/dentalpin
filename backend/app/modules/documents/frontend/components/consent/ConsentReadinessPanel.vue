<script setup lang="ts">
export interface ConsentOverridesPayload {
  patient_id_document?: string | null
  patient_birth_date?: string | null
  patient_phone?: string | null
  professional_license?: string | null
}

const props = defineProps<{
  missingVariables: string[]
  canWritePatient: boolean
  busy?: boolean
}>()

const emit = defineEmits<{
  complete: [payload: { overrides: ConsentOverridesPayload, saveToPatient: boolean }]
  skip: []
  cancel: []
}>()

const { t } = useI18n()

const PATIENT_FIELDS = new Set(['patient_id_document', 'patient_birth_date', 'patient_phone'])

const form = reactive({
  patient_id_document: '',
  patient_birth_date: '',
  patient_phone: '',
  professional_license: ''
})

const saveToPatient = ref(true)

watch(
  () => props.missingVariables,
  () => {
    form.patient_id_document = ''
    form.patient_birth_date = ''
    form.patient_phone = ''
    form.professional_license = ''
    saveToPatient.value = true
  }
)

const hasMissingPatientField = computed(() =>
  props.missingVariables.some(name => PATIENT_FIELDS.has(name))
)

const hasAnyInput = computed(() =>
  props.missingVariables.some((name) => {
    const val = form[name as keyof typeof form]
    return typeof val === 'string' && val.trim().length > 0
  })
)

function submitComplete() {
  const overrides: ConsentOverridesPayload = {}
  if (props.missingVariables.includes('patient_id_document') && form.patient_id_document.trim()) {
    overrides.patient_id_document = form.patient_id_document.trim()
  }
  if (props.missingVariables.includes('patient_birth_date') && form.patient_birth_date.trim()) {
    overrides.patient_birth_date = form.patient_birth_date.trim()
  }
  if (props.missingVariables.includes('patient_phone') && form.patient_phone.trim()) {
    overrides.patient_phone = form.patient_phone.trim()
  }
  if (props.missingVariables.includes('professional_license') && form.professional_license.trim()) {
    overrides.professional_license = form.professional_license.trim()
  }
  emit('complete', {
    overrides,
    saveToPatient: props.canWritePatient && hasMissingPatientField.value && saveToPatient.value
  })
}
</script>

<template>
  <div
    class="rounded-lg border border-warning/40 bg-warning/5 p-3.5 space-y-3"
    data-testid="consent-readiness-panel"
  >
    <div class="space-y-1">
      <div class="flex items-center gap-2 font-semibold text-sm text-warning">
        <UIcon
          name="i-lucide-alert-triangle"
          class="w-4 h-4 shrink-0"
        />
        <span>{{ t('documents.consent.beforeSigningTitle') }}</span>
      </div>
      <p class="text-xs text-muted-foreground">
        {{ t('documents.consent.beforeSigningHelp') }}
      </p>
    </div>

    <div class="space-y-2.5">
      <div
        v-if="missingVariables.includes('patient_id_document')"
        class="space-y-1"
      >
        <label class="block text-xs font-medium">
          {{ t('documents.consent.missingField.patient_id_document') }}
        </label>
        <UInput
          v-model="form.patient_id_document"
          maxlength="50"
          autocomplete="off"
          class="w-full"
          data-testid="missing-input-patient_id_document"
        />
      </div>

      <div
        v-if="missingVariables.includes('patient_birth_date')"
        class="space-y-1"
      >
        <label class="block text-xs font-medium">
          {{ t('documents.consent.missingField.patient_birth_date') }}
        </label>
        <UInput
          v-model="form.patient_birth_date"
          type="date"
          class="w-full"
          data-testid="missing-input-patient_birth_date"
        />
      </div>

      <div
        v-if="missingVariables.includes('patient_phone')"
        class="space-y-1"
      >
        <label class="block text-xs font-medium">
          {{ t('documents.consent.missingField.patient_phone') }}
        </label>
        <UInput
          v-model="form.patient_phone"
          type="tel"
          maxlength="20"
          class="w-full"
          data-testid="missing-input-patient_phone"
        />
      </div>

      <div
        v-if="missingVariables.includes('professional_license')"
        class="space-y-1"
      >
        <label class="block text-xs font-medium">
          {{ t('documents.consent.missingField.professional_license') }}
        </label>
        <UInput
          v-model="form.professional_license"
          maxlength="50"
          class="w-full"
          data-testid="missing-input-professional_license"
        />
        <p class="text-xs text-muted-foreground">
          {{ t('documents.consent.licenseSettingsHint') }}
        </p>
      </div>
    </div>

    <UCheckbox
      v-if="canWritePatient && hasMissingPatientField"
      v-model="saveToPatient"
      :label="t('documents.consent.saveToPatient')"
      data-testid="consent-save-to-patient"
    />

    <div class="flex flex-wrap gap-2 pt-1">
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
