<script setup lang="ts">
/**
 * Modal for linking existing on-account payments of the patient to a manual
 * (non-budget) invoice. Candidates arrive in FIFO order (oldest first) and
 * are preselected FIFO until the invoice's balance due is covered.
 */

import type { ApplyOnAccountResponse, OnAccountPaymentCandidate } from '~~/app/types'
import { errorMessage } from '~~/app/utils/error'
import { intlLocale } from '~~/app/utils/intlLocale'
import { paymentMethodLabel } from '~~/app/utils/paymentMethod'
import { parseDateOnly } from '~~/app/utils/wallClock'

const props = withDefaults(defineProps<{
  open: boolean
  invoiceId: string
  invoiceNumber?: string | null
  patientName?: string
  balanceDue: number
  candidates: OnAccountPaymentCandidate[]
}>(), {
  invoiceNumber: undefined,
  patientName: undefined
})

const emit = defineEmits<{
  (e: 'update:open', value: boolean): void
  (e: 'applied', result: ApplyOnAccountResponse): void
}>()

const { t, locale } = useI18n()
const { applyOnAccount } = useInvoices()
const { format: formatCurrency } = useCurrency()
const toast = useToast()

const selectedIds = ref<string[]>([])
const isSubmitting = ref(false)
const errorMsg = ref<string | null>(null)

function toCents(value: number | string | null | undefined): number {
  return Math.round(Number(value || 0) * 100)
}

function preselectFifo(): string[] {
  let remainingCents = Math.max(0, toCents(props.balanceDue))
  const picked: string[] = []
  for (const cand of props.candidates) {
    if (remainingCents <= 0) break
    const availCents = Math.max(0, toCents(cand.available))
    if (availCents <= 0) continue
    picked.push(cand.id)
    remainingCents -= availCents
  }
  return picked
}

watch(
  [() => props.open, () => props.candidates, () => props.balanceDue],
  ([isOpen]) => {
    if (isOpen) {
      selectedIds.value = preselectFifo()
      errorMsg.value = null
    }
  },
  { immediate: true }
)

const title = computed(() => {
  const base = t('invoice.onAccount.modalTitle')
  const number = props.invoiceNumber ?? t('invoice.draftNoNumber')
  return `${base} · ${number}`
})

const selectedSet = computed(() => new Set(selectedIds.value))

const selectedAvailableCents = computed(() =>
  props.candidates.reduce((acc, cand) => (
    selectedSet.value.has(cand.id) ? acc + Math.max(0, toCents(cand.available)) : acc
  ), 0)
)

const balanceDueCents = computed(() => Math.max(0, toCents(props.balanceDue)))
const willApplyCents = computed(() => Math.min(selectedAvailableCents.value, balanceDueCents.value))
const remainingAfterCents = computed(() => Math.max(0, balanceDueCents.value - willApplyCents.value))

const willApply = computed(() => willApplyCents.value / 100)
const remainingAfter = computed(() => remainingAfterCents.value / 100)

function fmt(value: number | string): string {
  return formatCurrency(Number(value || 0))
}

function formatDate(dateStr: string): string {
  return parseDateOnly(dateStr).toLocaleDateString(intlLocale(locale.value))
}

function toggleCandidate(id: string) {
  if (selectedSet.value.has(id)) {
    selectedIds.value = selectedIds.value.filter(existing => existing !== id)
  } else {
    selectedIds.value = [...selectedIds.value, id]
  }
}

function close() {
  emit('update:open', false)
}

async function handleConfirm() {
  if (!selectedIds.value.length || isSubmitting.value) return
  errorMsg.value = null
  isSubmitting.value = true
  try {
    const result = await applyOnAccount(props.invoiceId, {
      payment_ids: selectedIds.value
    })
    toast.add({
      title: t('invoice.messages.onAccountApplied'),
      description: fmt(result.applied_amount),
      color: 'success'
    })
    emit('applied', result)
    emit('update:open', false)
  } catch (e: unknown) {
    errorMsg.value = errorMessage(e, t('invoice.errors.applyOnAccount'))
  } finally {
    isSubmitting.value = false
  }
}
</script>

<template>
  <UModal
    :open="open"
    :title="title"
    :description="patientName"
    :ui="{
      content: 'max-h-[90vh] flex flex-col',
      body: 'overflow-y-auto'
    }"
    @update:open="emit('update:open', $event)"
  >
    <template #body>
      <div class="space-y-4">
        <p class="text-sm text-subtle">
          {{ t('invoice.onAccount.modalDescription') }}
        </p>

        <div
          v-if="!candidates.length"
          class="rounded-md border border-default bg-elevated px-4 py-6 text-center text-sm text-subtle"
        >
          {{ t('invoice.onAccount.empty') }}
        </div>

        <ul
          v-else
          class="divide-y divide-[var(--color-border-subtle)] rounded-md border border-default"
        >
          <li
            v-for="cand in candidates"
            :key="cand.id"
          >
            <label
              class="flex cursor-pointer items-center gap-3 px-3 py-2.5 transition-colors hover:bg-elevated"
            >
              <input
                type="checkbox"
                class="h-4 w-4 rounded border-default text-primary-accent focus:ring-primary-accent"
                :checked="selectedSet.has(cand.id)"
                :disabled="isSubmitting"
                @change="toggleCandidate(cand.id)"
              >
              <div class="min-w-0 flex-1">
                <div class="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm font-medium text-default">
                  <span>{{ formatDate(cand.payment_date) }}</span>
                  <span class="text-subtle">·</span>
                  <span>{{ paymentMethodLabel(t, cand.method) }}</span>
                </div>
                <p
                  v-if="cand.reference"
                  class="truncate text-xs text-subtle"
                >
                  {{ cand.reference }}
                </p>
              </div>
              <div class="text-end tabular-nums">
                <p class="text-sm font-semibold text-default">
                  {{ fmt(cand.available) }}
                </p>
                <p class="text-xs text-subtle">
                  {{ t('invoice.onAccount.available') }} / {{ fmt(cand.amount) }}
                </p>
              </div>
            </label>
          </li>
        </ul>

        <dl
          v-if="candidates.length"
          class="space-y-1.5 rounded-md border border-default bg-elevated px-3 py-2.5 text-sm"
        >
          <div class="flex items-center justify-between gap-4">
            <dt class="text-subtle">
              {{ t('invoice.onAccount.balanceDue') }}
            </dt>
            <dd class="tabular-nums font-medium text-default">
              {{ fmt(balanceDue) }}
            </dd>
          </div>
          <div class="flex items-center justify-between gap-4">
            <dt class="text-subtle">
              {{ t('invoice.onAccount.willApply') }}
            </dt>
            <dd class="tabular-nums font-semibold text-success-accent">
              {{ fmt(willApply) }}
            </dd>
          </div>
          <div class="flex items-center justify-between gap-4 border-t border-default pt-1.5">
            <dt class="text-subtle">
              {{ t('invoice.onAccount.remainingAfter') }}
            </dt>
            <dd class="tabular-nums font-medium text-default">
              {{ fmt(remainingAfter) }}
            </dd>
          </div>
        </dl>

        <p
          v-if="errorMsg"
          class="text-sm text-danger-accent"
        >
          {{ errorMsg }}
        </p>
      </div>
    </template>

    <template #footer>
      <div class="flex w-full flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <UButton
          variant="ghost"
          color="neutral"
          :disabled="isSubmitting"
          @click="close"
        >
          {{ t('common.cancel') }}
        </UButton>
        <UButton
          color="primary"
          icon="i-lucide-wallet"
          :loading="isSubmitting"
          :disabled="!selectedIds.length || willApplyCents <= 0 || isSubmitting"
          @click="handleConfirm"
        >
          {{ t('invoice.onAccount.confirm', { amount: fmt(willApply) }) }}
        </UButton>
      </div>
    </template>
  </UModal>
</template>
