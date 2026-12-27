<script setup lang="ts">
import type { ApiResponse, TreatmentCreate } from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'
import type { PerformedTreatmentOptions } from '../../composables/useTreatments'

const props = defineProps<{
  patientId: string
  treatment: TreatmentCreate | null
  /** Pre-resolved quote for an existing treatment (avoids re-running price-preview). */
  initialQuote?: { price: string | null, catalog_names: Record<string, string> | null } | null
  rememberedProfessionalId?: string | null
  disabled?: boolean
}>()
const options = defineModel<PerformedTreatmentOptions | null>({ required: true })
const selectOpen = defineModel<boolean>('selectOpen', { default: false })

type PricePreview = { price: string | null, catalog_names: Record<string, string> | null }

const { t, locale } = useI18n()
const api = useApi()
const { symbol } = useCurrency()
const { can } = usePermissions()
const resolveProfessional = useVisitProfessional()
const appointmentProfessional = ref<string | null>(null)
const performer = ref<string | null>(null)
const selectInitialized = ref(false)
const manuallySelected = ref(false)
const loadingProfessional = ref(true)
const quote = ref<PricePreview | null>(null)
const loadingPrice = ref(false)
const priceError = ref(false)
const amount = ref('')
const retries = ref(0)
const mayOverride = computed(() => can(PERMISSIONS.odontogram.treatmentsPriceOverride))
const draft = computed(() => props.treatment ? JSON.stringify(props.treatment) : null)
const enteredAmount = computed(() => amount.value.trim().replace(',', '.'))
const validAmount = computed(() => !enteredAmount.value || /^\d{1,8}(?:\.\d{1,2})?$/.test(enteredAmount.value))
const defaultProfessionalId = computed(() =>
  props.rememberedProfessionalId ?? appointmentProfessional.value
)
const fallbackProfessionalId = computed(() =>
  props.rememberedProfessionalId ? appointmentProfessional.value : null
)
const usingAppointmentProfessional = computed(() =>
  !manuallySelected.value
  && !!appointmentProfessional.value
  && performer.value === appointmentProfessional.value
  && props.rememberedProfessionalId !== performer.value
)
const treatmentName = computed(() => {
  const names = quote.value?.catalog_names
  const type = props.treatment?.clinical_type
  return names?.[locale.value] || names?.en || names?.es || (type ? t(`odontogram.treatments.types.${type}`) : '')
})

function handlePerformerChange(value: string | null) {
  performer.value = value
  if (selectInitialized.value) {
    manuallySelected.value = true
  }
}

onMounted(async () => {
  appointmentProfessional.value = await resolveProfessional(props.patientId)
  loadingProfessional.value = false
})

watch([draft, () => props.initialQuote, retries], async ([serialized, initialQuote], _, onCleanup) => {
  quote.value = null
  amount.value = ''
  priceError.value = false
  if (initialQuote !== undefined) {
    loadingPrice.value = false
    if (!initialQuote) return
    quote.value = initialQuote
    amount.value = initialQuote.price ?? ''
    return
  }
  loadingPrice.value = !!serialized
  if (!serialized || !props.treatment) return

  let current = true
  onCleanup(() => {
    current = false
  })
  try {
    const { data } = await api.post<ApiResponse<PricePreview>>(
      `/api/v1/odontogram/patients/${props.patientId}/treatments/price-preview`,
      // Price preview does not depend on status; normalize the UI-only 'existing' value.
      { ...props.treatment, status: 'planned' },
      { errorToast: false }
    )
    if (!current) return
    quote.value = data
    amount.value = data.price ?? ''
  } catch {
    if (current) priceError.value = true
  } finally {
    if (current) loadingPrice.value = false
  }
}, { immediate: true })

watchEffect(() => {
  if (
    !quote.value
    || priceError.value
    || loadingPrice.value
    || loadingProfessional.value
    || !performer.value
    || (mayOverride.value && !validAmount.value)
  ) {
    options.value = null
    return
  }
  const override = mayOverride.value && enteredAmount.value
    && (quote.value.price == null || Number(enteredAmount.value) !== Number(quote.value.price))
    ? enteredAmount.value
    : undefined
  options.value = {
    performedBy: performer.value,
    price: override,
    quotedPrice: quote.value.price,
    manualProfessional: manuallySelected.value
  }
})
</script>

<template>
  <div class="space-y-3">
    <p
      v-if="treatmentName"
      class="font-medium text-default"
    >
      {{ treatmentName }}
    </p>
    <div class="grid gap-3 sm:grid-cols-2">
      <UFormField :label="t('odontogram.treatments.performedBy')">
        <USkeleton
          v-if="loadingProfessional"
          class="h-9 w-full"
        />
        <PerformedBySelect
          v-else
          v-model:open="selectOpen"
          :model-value="performer"
          :default-id="defaultProfessionalId"
          :fallback-default-id="fallbackProfessionalId"
          :disabled="disabled"
          :placeholder="t('odontogram.treatments.performedBy')"
          @update:model-value="handlePerformerChange"
          @ready="selectInitialized = true"
        />
        <p
          v-if="usingAppointmentProfessional"
          class="mt-1 text-xs text-muted"
        >
          {{ t('odontogram.performed.fromAppointment') }}
        </p>
      </UFormField>

      <UFormField
        :label="t('odontogram.performed.totalPrice')"
        :error="mayOverride && !validAmount ? t('odontogram.performed.invalidPrice') : undefined"
      >
        <USkeleton
          v-if="loadingPrice"
          class="h-9 w-full"
        />
        <UButton
          v-else-if="priceError"
          color="error"
          variant="soft"
          :label="t('odontogram.performed.retryPrice')"
          @click="retries++"
        />
        <UInput
          v-else-if="quote && mayOverride"
          v-model="amount"
          class="w-full"
          inputmode="decimal"
          :disabled="disabled"
        >
          <template #trailing>
            {{ symbol() }}
          </template>
        </UInput>
        <Money
          v-else-if="quote?.price != null"
          :value="quote.price"
        />
        <span
          v-else
          class="text-muted"
        >—</span>
      </UFormField>
    </div>
  </div>
</template>
