<script setup lang="ts">
import {
  useConsentProfessionalDefault,
  type ConsentProfessionalSource,
  type ConsentProfessionalSuggestion
} from '../../composables/useConsentProfessionalDefault'

const model = defineModel<string | null>({ default: null })

const props = defineProps<{
  patientId: string
  disabled?: boolean
  // The professional of the appointment the consent is prepared for (inbox "Missing" rows).
  presetId?: string | null
}>()

const emit = defineEmits<{
  resolved: [suggestion: ConsentProfessionalSuggestion]
}>()

const { t } = useI18n()
const { professionals, fetchProfessionals, getProfessionalFullName, isLoading } = useProfessionals()
const { resolveDefault } = useConsentProfessionalDefault()

const suggestedId = ref<string | null>(null)
const suggestedSource = ref<ConsentProfessionalSource | 'appointment'>(null)
const userTouched = ref(false)

const items = computed(() =>
  professionals.value.map(p => ({
    label: getProfessionalFullName(p),
    value: p.id
  }))
)

const sourceHintKey = computed(() => {
  if (!suggestedSource.value || !model.value || model.value !== suggestedId.value) return ''
  if (suggestedSource.value === 'appointment') return 'documents.consents.professionalFromAppointment'
  if (suggestedSource.value === 'today_appointment') return 'documents.consent.defaultFromTodayAppointment'
  if (suggestedSource.value === 'treatment_plan') return 'documents.consent.defaultFromTreatmentPlan'
  if (suggestedSource.value === 'current_user') return 'documents.consent.defaultFromCurrentUser'
  return ''
})

function onSelect(value: string | undefined) {
  userTouched.value = true
  model.value = value ?? null
}

async function init() {
  if (professionals.value.length === 0) {
    await fetchProfessionals()
  }
  if (props.presetId && professionals.value.some(p => p.id === props.presetId)) {
    suggestedId.value = props.presetId
    suggestedSource.value = 'appointment'
    if (!userTouched.value && !model.value) model.value = props.presetId
    emit('resolved', { professionalId: props.presetId, source: null })
    return
  }
  const suggestion = await resolveDefault(props.patientId, professionals.value)
  suggestedId.value = suggestion.professionalId
  suggestedSource.value = suggestion.source
  if (!userTouched.value && !model.value && suggestion.professionalId) {
    model.value = suggestion.professionalId
  }
  emit('resolved', suggestion)
}

watch(() => props.patientId, () => {
  userTouched.value = false
  model.value = null
  void init()
})

onMounted(() => {
  void init()
})
</script>

<template>
  <div class="space-y-1">
    <label class="block text-sm font-medium">
      {{ t('documents.consent.practitioner') }}
      <span class="text-error">*</span>
    </label>
    <USelect
      :model-value="model ?? undefined"
      :items="items"
      value-key="value"
      label-key="label"
      :placeholder="t('documents.consent.selectPractitioner')"
      :loading="isLoading"
      :disabled="disabled"
      icon="i-lucide-stethoscope"
      class="w-full"
      data-testid="consent-professional-select"
      @update:model-value="onSelect"
    />
    <p
      v-if="sourceHintKey"
      class="text-xs text-muted-foreground"
      data-testid="consent-professional-source"
    >
      {{ t(sourceHintKey) }}
    </p>
    <p
      v-else-if="!model && !isLoading"
      class="text-xs text-muted-foreground"
      data-testid="consent-professional-required"
    >
      {{ t('documents.consent.practitionerRequired') }}
    </p>
  </div>
</template>
