<script setup lang="ts">
/**
 * ChangeInstallmentsModal — adjust the number of instalments on a pending plan item.
 *
 * Completed sessions are immutable and never modified; reducing below their
 * count is refused with a clear inline message.
 */
import type { PlannedTreatmentItem } from '~~/app/types'
import {
  MAX_INSTALLMENTS,
  buildInstallmentLabels,
  parseChangeInstallments
} from '~~/app/utils/planInstallments'

const props = defineProps<{
  open: boolean
  item: PlannedTreatmentItem | null
  itemName: string
  loading?: boolean
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  'confirm': [payload: { installments: number, installment_labels: string[] }]
  'cancel': []
}>()

const { t } = useI18n()
const { format: formatCurrency } = useCurrency()

const activeSessions = computed(() =>
  (props.item?.sessions ?? []).filter(s => s.status !== 'cancelled')
)

const completedCount = computed(() =>
  activeSessions.value.filter(s => s.status === 'completed').length
)

const currentCount = computed(() => Math.max(activeSessions.value.length, 1))

const unitPrice = computed(() => {
  const pending = activeSessions.value.filter(s => s.status === 'pending')
  if (pending.length > 0) {
    return Number(pending[pending.length - 1]!.amount) || 0
  }
  const completed = activeSessions.value.filter(s => s.status === 'completed')
  if (completed.length > 0) {
    return Number(completed[completed.length - 1]!.amount) || 0
  }
  return Number(props.item?.treatment?.price_snapshot) || 0
})

const rawCount = ref<string>('1')

watch(
  [() => props.open, () => props.item],
  ([isOpen]) => {
    if (isOpen) {
      rawCount.value = String(currentCount.value)
    }
  },
  { immediate: true }
)

const validation = computed(() => parseChangeInstallments(rawCount.value, completedCount.value))

const errorMessage = computed(() => {
  if (validation.value.valid || !validation.value.errorKey) return null
  if (validation.value.errorKey === 'belowCompleted') {
    return t('clinical.plans.instalments.errors.belowCompleted', { count: completedCount.value })
  }
  if (validation.value.errorKey === 'outOfRange') {
    return t('clinical.plans.instalments.errors.changeRange', {
      min: Math.max(1, completedCount.value),
      max: MAX_INSTALLMENTS
    })
  }
  return t('clinical.plans.instalments.errors.invalidInteger')
})

const previewTotal = computed(() => {
  if (!validation.value.valid || validation.value.value === null) return null
  return validation.value.value * unitPrice.value
})

const delta = computed(() => {
  if (!validation.value.valid || validation.value.value === null) return 0
  return validation.value.value - currentCount.value
})

const canSubmit = computed(() =>
  validation.value.valid
  && validation.value.value !== null
  && validation.value.value !== currentCount.value
  && !props.loading
)

function handleSubmit() {
  if (!canSubmit.value || validation.value.value === null) return
  const count = validation.value.value
  emit('confirm', {
    installments: count,
    installment_labels: buildInstallmentLabels(count, t)
  })
}

function handleCancel() {
  emit('update:open', false)
  emit('cancel')
}
</script>

<template>
  <UModal
    :open="open"
    @update:open="emit('update:open', $event)"
  >
    <template #content>
      <form
        class="p-5 space-y-4"
        data-testid="change-installments-modal"
        @submit.prevent="handleSubmit"
      >
        <div class="flex items-start justify-between gap-3">
          <div>
            <h2 class="text-h3 text-default">
              {{ t('clinical.plans.instalments.changeTitle') }}
            </h2>
            <p class="text-caption text-muted mt-0.5">
              {{ itemName }}
            </p>
          </div>
          <UButton
            type="button"
            variant="ghost"
            color="neutral"
            icon="i-lucide-x"
            size="sm"
            :aria-label="t('common.close')"
            @click="handleCancel"
          />
        </div>

        <div
          v-if="completedCount > 0"
          class="flex items-start gap-2 p-3 rounded-lg bg-surface-muted text-xs text-muted"
          data-testid="change-installments-completed-hint"
        >
          <UIcon
            name="i-lucide-info"
            class="w-4 h-4 shrink-0 mt-0.5 text-primary-accent"
          />
          <span>
            {{ t('clinical.plans.instalments.completedImmutableHint', { count: completedCount }) }}
          </span>
        </div>

        <UFormField
          :label="t('clinical.plans.instalments.fieldLabel')"
          :error="errorMessage || undefined"
        >
          <UInput
            v-model="rawCount"
            type="number"
            :min="Math.max(1, completedCount)"
            :max="MAX_INSTALLMENTS"
            step="1"
            data-testid="change-installments-input"
          />
        </UFormField>

        <p
          v-if="errorMessage"
          class="text-xs text-danger-accent"
          data-testid="change-installments-error"
        >
          {{ errorMessage }}
        </p>

        <div
          v-if="previewTotal !== null"
          class="p-3 rounded-lg border border-default bg-surface-muted/40 space-y-1 text-sm"
          data-testid="change-installments-preview"
        >
          <div class="flex items-center justify-between">
            <span class="text-muted">{{ t('clinical.plans.instalments.newTotal') }}</span>
            <span class="font-semibold tnum">
              {{ validation.value }} × {{ formatCurrency(unitPrice) }} = {{ formatCurrency(previewTotal) }}
            </span>
          </div>
          <div
            v-if="delta !== 0"
            class="text-xs text-muted"
          >
            {{
              delta > 0
                ? t('clinical.plans.instalments.willAdd', { count: delta })
                : t('clinical.plans.instalments.willRemove', { count: Math.abs(delta) })
            }}
          </div>
        </div>

        <div class="flex justify-end gap-2 pt-1">
          <UButton
            type="button"
            variant="ghost"
            @click="handleCancel"
          >
            {{ t('actions.cancel') }}
          </UButton>
          <UButton
            type="submit"
            color="primary"
            :disabled="!canSubmit"
            :loading="loading"
            data-testid="change-installments-submit"
          >
            {{ t('common.save') }}
          </UButton>
        </div>
      </form>
    </template>
  </UModal>
</template>
