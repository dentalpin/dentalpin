<script setup lang="ts">
/**
 * Modal for linking existing unlinked payments of the patient (on-account
 * or held on a quote) to a manual (non-budget) invoice.
 *
 * - On-account candidates arrive in FIFO order and are preselected FIFO
 *   until the invoice's balance due is covered.
 * - Quote-held candidates are NEVER preselected: the user must explicitly
 *   choose Option A ("This invoice belongs to quote PRE-xxxx") or Option B
 *   ("Move this payment to this invoice") for each one.
 */

import type {
  ApplyOnAccountResponse,
  BudgetPaymentAction,
  OnAccountPaymentCandidate
} from '~~/app/types'
import { errorMessage } from '~~/app/utils/error'
import { intlLocale } from '~~/app/utils/intlLocale'
import { paymentMethodLabel } from '~~/app/utils/paymentMethod'
import { parseDateOnly } from '~~/app/utils/wallClock'

type BudgetChoice = 'none' | 'link_invoice' | 'reallocate'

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

const selectedOnAccountIds = ref<string[]>([])
const budgetChoices = ref<Record<string, BudgetChoice>>({})
const isSubmitting = ref(false)
const errorMsg = ref<string | null>(null)

function toCents(value: number | string | null | undefined): number {
  return Math.round(Number(value || 0) * 100)
}

const onAccountCandidates = computed(() =>
  props.candidates.filter(c => (c.source_type ?? 'on_account') === 'on_account')
)

const budgetCandidates = computed(() =>
  props.candidates.filter(c => c.source_type === 'budget')
)

function preselectOnAccountFifo(): string[] {
  let remainingCents = Math.max(0, toCents(props.balanceDue))
  const picked: string[] = []
  for (const cand of onAccountCandidates.value) {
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
      selectedOnAccountIds.value = preselectOnAccountFifo()
      const next: Record<string, BudgetChoice> = {}
      for (const cand of budgetCandidates.value) {
        next[cand.id] = 'none'
      }
      budgetChoices.value = next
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

const selectedOnAccountSet = computed(() => new Set(selectedOnAccountIds.value))

const activeBudgetActions = computed<BudgetPaymentAction[]>(() => {
  const actions: BudgetPaymentAction[] = []
  for (const cand of budgetCandidates.value) {
    const choice = budgetChoices.value[cand.id] ?? 'none'
    if (choice === 'link_invoice' || choice === 'reallocate') {
      actions.push({ payment_id: cand.id, mode: choice })
    }
  }
  return actions
})

const linkedBudgetIdSelected = computed<string | null>(() => {
  for (const cand of budgetCandidates.value) {
    if (budgetChoices.value[cand.id] === 'link_invoice' && cand.budget_id) {
      return cand.budget_id
    }
  }
  return null
})

function isLinkOptionDisabled(cand: OnAccountPaymentCandidate): boolean {
  if (!cand.can_link_invoice) return true
  if (linkedBudgetIdSelected.value && cand.budget_id && linkedBudgetIdSelected.value !== cand.budget_id) {
    return true
  }
  return false
}

function setBudgetChoice(cand: OnAccountPaymentCandidate, choice: BudgetChoice) {
  if (choice === 'link_invoice' && isLinkOptionDisabled(cand)) return
  budgetChoices.value = {
    ...budgetChoices.value,
    [cand.id]: choice
  }
}

const balanceDueCents = computed(() => Math.max(0, toCents(props.balanceDue)))

/**
 * Compute per-candidate amount that will actually be applied (mirrors backend order:
 * on-account first, then Option B reallocate, then Option A link_invoice).
 */
const reallocateDeductionsByBudget = computed<{ budgetNumber: string, amount: number }[]>(() => {
  let remaining = balanceDueCents.value
  for (const cand of onAccountCandidates.value) {
    if (!selectedOnAccountSet.value.has(cand.id) || remaining <= 0) continue
    remaining = Math.max(0, remaining - Math.max(0, toCents(cand.available)))
  }
  const byBudget = new Map<string, number>()
  for (const cand of budgetCandidates.value) {
    if (budgetChoices.value[cand.id] !== 'reallocate' || remaining <= 0) continue
    const take = Math.min(remaining, Math.max(0, toCents(cand.available)))
    if (take > 0) {
      const label = cand.budget_number ?? ''
      byBudget.set(label, (byBudget.get(label) ?? 0) + take)
      remaining -= take
    }
  }
  return Array.from(byBudget.entries()).map(([budgetNumber, cents]) => ({
    budgetNumber,
    amount: cents / 100
  }))
})

const selectedAvailableCents = computed(() => {
  let total = 0
  for (const cand of onAccountCandidates.value) {
    if (selectedOnAccountSet.value.has(cand.id)) {
      total += Math.max(0, toCents(cand.available))
    }
  }
  for (const cand of budgetCandidates.value) {
    const choice = budgetChoices.value[cand.id]
    if (choice === 'link_invoice' || choice === 'reallocate') {
      total += Math.max(0, toCents(cand.available))
    }
  }
  return total
})

const willApplyCents = computed(() => Math.min(selectedAvailableCents.value, balanceDueCents.value))
const remainingAfterCents = computed(() => Math.max(0, balanceDueCents.value - willApplyCents.value))

const willApply = computed(() => willApplyCents.value / 100)
const remainingAfter = computed(() => remainingAfterCents.value / 100)

const hasAnySelection = computed(() =>
  selectedOnAccountIds.value.length > 0 || activeBudgetActions.value.length > 0
)

function fmt(value: number | string): string {
  return formatCurrency(Number(value || 0))
}

function formatDate(dateStr: string): string {
  return parseDateOnly(dateStr).toLocaleDateString(intlLocale(locale.value))
}

function budgetStatusLabel(status?: string | null): string {
  if (!status) return ''
  return t(`budget.status.${status}`)
}

function toggleOnAccountCandidate(id: string) {
  if (selectedOnAccountSet.value.has(id)) {
    selectedOnAccountIds.value = selectedOnAccountIds.value.filter(existing => existing !== id)
  } else {
    selectedOnAccountIds.value = [...selectedOnAccountIds.value, id]
  }
}

function close() {
  emit('update:open', false)
}

async function handleConfirm() {
  if (!hasAnySelection.value || isSubmitting.value) return
  errorMsg.value = null
  isSubmitting.value = true
  try {
    const payload: {
      payment_ids?: string[]
      budget_actions?: BudgetPaymentAction[]
    } = {}
    if (selectedOnAccountIds.value.length) {
      payload.payment_ids = selectedOnAccountIds.value
    }
    if (activeBudgetActions.value.length) {
      payload.budget_actions = activeBudgetActions.value
    }
    const result = await applyOnAccount(props.invoiceId, payload)
    toast.add({
      title: t('invoice.messages.onAccountApplied'),
      description: fmt(result.applied_amount),
      color: 'success'
    })
    if (result.unmatched_line_count && result.unmatched_line_count > 0) {
      toast.add({
        title: t('invoice.onAccount.unmatchedLinesNoticeTitle'),
        description: t('invoice.onAccount.unmatchedLinesNotice', { count: result.unmatched_line_count }),
        color: 'warning'
      })
    }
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

        <!-- On-account (collected without invoice or quote) -->
        <div
          v-if="onAccountCandidates.length"
          class="space-y-2"
        >
          <p
            v-if="budgetCandidates.length"
            class="text-xs font-semibold uppercase tracking-wide text-subtle"
          >
            {{ t('invoice.onAccount.onAccountSectionTitle') }}
          </p>
          <ul class="divide-y divide-[var(--color-border-subtle)] rounded-md border border-default">
            <li
              v-for="cand in onAccountCandidates"
              :key="cand.id"
            >
              <label class="flex cursor-pointer items-center gap-3 px-3 py-2.5 transition-colors hover:bg-elevated">
                <input
                  type="checkbox"
                  class="h-4 w-4 rounded border-default text-primary-accent focus:ring-primary-accent"
                  :checked="selectedOnAccountSet.has(cand.id)"
                  :disabled="isSubmitting"
                  @change="toggleOnAccountCandidate(cand.id)"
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
        </div>

        <!-- Quote-held payments (explicit choice required per payment) -->
        <div
          v-if="budgetCandidates.length"
          class="space-y-2"
        >
          <p class="text-xs font-semibold uppercase tracking-wide text-subtle">
            {{ t('invoice.onAccount.budgetSectionTitle') }}
          </p>
          <ul class="divide-y divide-[var(--color-border-subtle)] rounded-md border border-default">
            <li
              v-for="cand in budgetCandidates"
              :key="cand.id"
              class="space-y-2.5 px-3 py-3"
            >
              <div class="flex items-start justify-between gap-3">
                <div class="min-w-0 flex-1">
                  <div class="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm font-medium text-default">
                    <span>{{ formatDate(cand.payment_date) }}</span>
                    <span class="text-subtle">·</span>
                    <span>{{ paymentMethodLabel(t, cand.method) }}</span>
                  </div>
                  <div class="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-subtle">
                    <UIcon
                      name="i-lucide-file-text"
                      class="h-3.5 w-3.5 shrink-0"
                    />
                    <span class="font-medium text-default">
                      {{ cand.budget_number }}
                    </span>
                    <UBadge
                      v-if="cand.budget_status"
                      size="xs"
                      variant="subtle"
                      color="neutral"
                    >
                      {{ budgetStatusLabel(cand.budget_status) }}
                    </UBadge>
                  </div>
                </div>
                <div class="text-end tabular-nums">
                  <p class="text-sm font-semibold text-default">
                    {{ fmt(cand.available) }}
                  </p>
                  <p class="text-xs text-subtle">
                    {{ t('invoice.onAccount.available') }}
                  </p>
                </div>
              </div>

              <!-- Explicit per-payment choices -->
              <div class="space-y-1.5 ps-1 text-xs">
                <label class="flex cursor-pointer items-center gap-2 text-subtle">
                  <input
                    type="radio"
                    :name="`budget-choice-${cand.id}`"
                    :checked="(budgetChoices[cand.id] ?? 'none') === 'none'"
                    :disabled="isSubmitting"
                    @change="setBudgetChoice(cand, 'none')"
                  >
                  <span>{{ t('invoice.onAccount.budgetChoiceNone') }}</span>
                </label>

                <label
                  v-if="cand.can_link_invoice"
                  class="flex items-start gap-2"
                  :class="isLinkOptionDisabled(cand) ? 'cursor-not-allowed opacity-50' : 'cursor-pointer text-default'"
                >
                  <input
                    type="radio"
                    class="mt-0.5"
                    :name="`budget-choice-${cand.id}`"
                    :checked="budgetChoices[cand.id] === 'link_invoice'"
                    :disabled="isSubmitting || isLinkOptionDisabled(cand)"
                    @change="setBudgetChoice(cand, 'link_invoice')"
                  >
                  <span>
                    <span class="font-medium">
                      {{ t('invoice.onAccount.budgetChoiceLink', { number: cand.budget_number }) }}
                    </span>
                    <span class="block text-subtle">
                      {{ t('invoice.onAccount.budgetChoiceLinkHint') }}
                    </span>
                  </span>
                </label>

                <label class="flex cursor-pointer items-start gap-2 text-default">
                  <input
                    type="radio"
                    class="mt-0.5"
                    :name="`budget-choice-${cand.id}`"
                    :checked="budgetChoices[cand.id] === 'reallocate'"
                    :disabled="isSubmitting"
                    @change="setBudgetChoice(cand, 'reallocate')"
                  >
                  <span>
                    <span class="font-medium">
                      {{ t('invoice.onAccount.budgetChoiceMove') }}
                    </span>
                    <span class="block text-subtle">
                      {{ t('invoice.onAccount.budgetChoiceMoveHint') }}
                    </span>
                  </span>
                </label>

                <p
                  v-if="budgetChoices[cand.id] === 'link_invoice' && cand.line_match_warning"
                  class="mt-1 rounded bg-amber-50 px-2.5 py-1.5 text-amber-900 dark:bg-amber-950 dark:text-amber-100"
                >
                  {{ t('invoice.onAccount.unmatchedLinesNotice', { count: cand.unmatched_line_count ?? 1 }) }}
                </p>
              </div>
            </li>
          </ul>
        </div>

        <!-- Explicit warning before confirming Option B -->
        <section
          v-if="reallocateDeductionsByBudget.length"
          class="rounded-md border-s-4 border-amber-400 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-100"
        >
          <p
            v-for="item in reallocateDeductionsByBudget"
            :key="item.budgetNumber"
            class="font-medium"
          >
            {{ t('invoice.onAccount.budgetMoveWarning', {
              number: item.budgetNumber,
              amount: fmt(item.amount)
            }) }}
          </p>
        </section>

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
          :disabled="!hasAnySelection || willApplyCents <= 0 || isSubmitting"
          @click="handleConfirm"
        >
          {{ t('invoice.onAccount.confirm', { amount: fmt(willApply) }) }}
        </UButton>
      </div>
    </template>
  </UModal>
</template>
