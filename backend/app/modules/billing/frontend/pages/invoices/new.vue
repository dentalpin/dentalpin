<script setup lang="ts">
import type { InvoiceItemCreate, MatchingBudgetCandidate, Patient, VatType } from '~~/app/types'
import { useRecipientTaxIdRequired } from '../../composables/useRecipientTaxIdRequired'
import { errorMessage } from '~~/app/utils/error'
import { lineAmounts, sumLineAmounts, type LineAmounts } from '../../utils/lineAmounts'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const toast = useToast()
const { createInvoice, findMatchingBudgets } = useInvoices()
const { currentClinic, fetchClinic, defaultPaymentTermDays } = useClinic()
const api = useApi()
const recipientTaxIdRequired = useRecipientTaxIdRequired()

// Track if coming from patient page
const comesFromPatient = computed(() => route.query.from === 'patient' && route.query.patient_id)
const backLabel = computed(() => comesFromPatient.value ? t('common.back') : t('invoice.title'))

// State
const isLoading = ref(false)
const vatTypes = ref<VatType[]>([])
const selectedPatient = ref<Patient | null>(null)

// Form data
// Billing party is not part of the payload: drafts take it from the
// patient dynamically and it is snapshotted on issue.
const form = ref({
  patient_id: '',
  payment_term_days: 30,
  due_date: '',
  internal_notes: '',
  public_notes: ''
})

// Items
const items = ref<InvoiceItemCreate[]>([])

// Item modal state
const isItemModalOpen = ref(false)

// Matching quote prompt (D2/D4)
const showMatchingBudgetModal = ref(false)
const matchingBudgets = ref<MatchingBudgetCandidate[]>([])
const selectedMatchingBudgetId = ref<string | null>(null)
const selectedMatchingBudget = computed(() =>
  matchingBudgets.value.find(b => b.budget_id === selectedMatchingBudgetId.value) ?? null
)

function openAddItemModal() {
  isItemModalOpen.value = true
}

function handleItemAdded(item: InvoiceItemCreate) {
  items.value.push({
    ...item,
    display_order: items.value.length
  })
}

// Load VAT types
onMounted(async () => {
  try {
    if (!currentClinic.value) await fetchClinic()
    form.value.payment_term_days = defaultPaymentTermDays.value
    const response = await api.get<{ data: VatType[] }>('/api/v1/catalog/vat-types')
    vatTypes.value = response.data
  } catch (e) {
    console.error('Failed to load VAT types:', e)
  }
})

// When patient is selected
function handlePatientSelect(patient: Patient | null) {
  selectedPatient.value = patient
  form.value.patient_id = patient?.id ?? ''
}

// Preselect the patient the page was opened for (`?patient_id=`, e.g. from the
// patient card). Best effort: on failure the selector stays empty, and a
// patient the user picked meanwhile is never overwritten.
const initialPatientId = typeof route.query.patient_id === 'string' ? route.query.patient_id : ''
if (initialPatientId) {
  api.get<{ data: Patient }>(`/api/v1/patients/${initialPatientId}`)
    .then((response) => {
      if (!selectedPatient.value) handlePatientSelect(response.data)
    })
    .catch(() => {})
}

// Remove item
function removeItem(index: number) {
  items.value.splice(index, 1)
  // Update display order
  items.value.forEach((item, i) => {
    item.display_order = i
  })
}

// Line amounts as the backend computes the draft (#1032): discount before VAT
function getItemAmounts(item: InvoiceItemCreate): LineAmounts {
  const vatRate = vatTypes.value.find(v => v.id === item.vat_type_id)?.rate || 0
  return lineAmounts(item, vatRate)
}

const totals = computed(() => sumLineAmounts(items.value.map(getItemAmounts)))

// Format currency — clinic-wide.
const { format: formatCurrency } = useCurrency()

// Submit
async function submitInvoice(matchedBudget: MatchingBudgetCandidate | null) {
  isLoading.value = true
  try {
    const matchByIndex = new Map<number, string>()
    if (matchedBudget) {
      for (const m of matchedBudget.matches) {
        if (m.exact_price_match && m.budget_item_id) {
          matchByIndex.set(m.item_index, m.budget_item_id)
        }
      }
    }
    const payloadItems = items.value.map((item, idx) => {
      const budgetItemId = matchByIndex.get(idx)
      return budgetItemId ? { ...item, budget_item_id: budgetItemId } : item
    })
    const invoice = await createInvoice({
      patient_id: form.value.patient_id,
      payment_term_days: form.value.payment_term_days,
      due_date: form.value.due_date || undefined,
      internal_notes: form.value.internal_notes || undefined,
      public_notes: form.value.public_notes || undefined,
      budget_id: matchedBudget?.budget_id,
      items: payloadItems
    })

    toast.add({
      title: t('common.success'),
      description: t('invoice.messages.created'),
      color: 'success'
    })

    showMatchingBudgetModal.value = false
    const queryParams = comesFromPatient.value
      ? `?from=patient&patientId=${route.query.patient_id}`
      : ''
    router.push(`/invoices/${invoice.id}${queryParams}`)
  } catch (e) {
    toast.add({
      title: t('common.error'),
      description: errorMessage(e, t('invoice.errors.create')),
      color: 'error'
    })
  } finally {
    isLoading.value = false
  }
}

async function handleSubmit() {
  if (!form.value.patient_id) {
    toast.add({
      title: t('common.error'),
      description: t('invoice.errors.patientRequired'),
      color: 'error'
    })
    return
  }

  if (items.value.length === 0) {
    toast.add({
      title: t('common.error'),
      description: t('invoice.errors.itemsRequired'),
      color: 'error'
    })
    return
  }

  const probes = items.value.map(item => ({
    catalog_item_id: item.catalog_item_id ?? null,
    quantity: item.quantity ?? 1,
    unit_price: Number(item.unit_price || 0)
  }))
  if (probes.some(p => p.catalog_item_id)) {
    isLoading.value = true
    try {
      const matches = await findMatchingBudgets(form.value.patient_id, probes)
      if (matches.length > 0) {
        matchingBudgets.value = matches
        selectedMatchingBudgetId.value = matches.length === 1 ? matches[0]!.budget_id : null
        showMatchingBudgetModal.value = true
        return
      }
    } finally {
      isLoading.value = false
    }
  }

  await submitInvoice(null)
}

function goBack() {
  if (comesFromPatient.value) {
    router.push(`/patients/${route.query.patient_id}`)
  } else {
    router.push('/invoices')
  }
}
</script>

<template>
  <div class="space-y-6">
    <!-- Header -->
    <div class="flex items-center gap-4">
      <UButton
        variant="ghost"
        color="neutral"
        icon="i-lucide-arrow-left"
        @click="goBack"
      >
        {{ backLabel }}
      </UButton>
      <h1 class="text-display text-default">
        {{ t('invoice.new') }}
      </h1>
    </div>

    <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
      <!-- Left column - Form -->
      <div class="lg:col-span-2 space-y-6">
        <!-- Patient selection -->
        <UCard>
          <template #header>
            <h3 class="font-semibold text-default">
              {{ t('invoice.patient') }}
            </h3>
          </template>

          <PatientVisualSelector
            :model-value="selectedPatient"
            @update:model-value="handlePatientSelect"
          />

          <!-- Billing info badges -->
          <div
            v-if="selectedPatient"
            class="mt-2 flex items-center gap-2"
          >
            <UBadge
              v-if="selectedPatient.has_complete_billing_info"
              color="success"
              variant="subtle"
              size="xs"
            >
              <UIcon
                name="i-lucide-check"
                class="w-3 h-3 me-1"
              />
              {{ t('invoice.billingDataComplete') }}
            </UBadge>
            <UBadge
              v-else
              color="warning"
              variant="subtle"
              size="xs"
            >
              <UIcon
                name="i-lucide-alert-triangle"
                class="w-3 h-3 me-1"
              />
              {{ recipientTaxIdRequired ? t('invoice.billingDataIncomplete') : t('invoice.noTaxId') }}
            </UBadge>
          </div>
          <p
            v-if="selectedPatient && !selectedPatient.has_complete_billing_info"
            class="text-xs text-warning-accent mt-1"
          >
            {{ recipientTaxIdRequired ? t('invoice.billingDataIncompleteHint') : t('invoice.noTaxIdHint') }}
            <NuxtLink
              :to="patientBillingEditPath(selectedPatient.id, route.fullPath)"
              class="underline"
            >
              {{ t('invoice.editPatientBilling') }}
            </NuxtLink>
          </p>
        </UCard>

        <!-- Payment terms (billing party comes from the patient) -->
        <UCard>
          <template #header>
            <h3 class="font-semibold text-default">
              {{ t('invoice.paymentTerms') }}
            </h3>
          </template>

          <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
            <UFormField :label="t('invoice.paymentTermDays')">
              <UInput
                v-model.number="form.payment_term_days"
                type="number"
                :min="0"
              />
            </UFormField>

            <UFormField :label="t('invoice.dueDate')">
              <UInput
                v-model="form.due_date"
                type="date"
              />
            </UFormField>
          </div>
        </UCard>

        <!-- Items -->
        <UCard>
          <template #header>
            <div class="flex items-center justify-between">
              <h3 class="font-semibold text-default">
                {{ t('invoice.items') }}
              </h3>
              <UButton
                icon="i-lucide-plus"
                size="sm"
                @click="openAddItemModal"
              >
                {{ t('invoice.addItem') }}
              </UButton>
            </div>
          </template>

          <!-- Empty state -->
          <div
            v-if="items.length === 0"
            class="text-center py-8 text-subtle"
          >
            <UIcon
              name="i-lucide-file-text"
              class="w-12 h-12 mx-auto mb-3 text-subtle"
            />
            <p>{{ t('budget.items.empty') }}</p>
            <UButton
              variant="outline"
              class="mt-3"
              icon="i-lucide-plus"
              @click="openAddItemModal"
            >
              {{ t('invoice.addItem') }}
            </UButton>
          </div>

          <!-- Items list -->
          <div
            v-else
            class="divide-y divide-[var(--color-border-subtle)]"
          >
            <div
              v-for="(item, index) in items"
              :key="index"
              class="py-4 flex items-start gap-4"
            >
              <div class="flex-1">
                <div class="flex items-center gap-2">
                  <span class="font-medium text-default">
                    {{ item.description }}
                  </span>
                  <span
                    v-if="item.tooth_number"
                    class="text-caption text-subtle"
                  >
                    #{{ item.tooth_number }}
                    <span v-if="item.surfaces?.length">({{ item.surfaces.join(', ') }})</span>
                  </span>
                </div>
                <p class="text-caption text-subtle mt-1">
                  {{ item.quantity }} x {{ formatCurrency(item.unit_price) }}
                  <span
                    v-if="item.discount_value"
                    class="text-success-accent"
                  >
                    - {{ item.discount_type === 'percentage' ? `${item.discount_value}%` : formatCurrency(item.discount_value) }}
                  </span>
                </p>
                <p
                  v-if="item.internal_code"
                  class="text-xs text-subtle mt-1"
                >
                  {{ item.internal_code }}
                </p>
              </div>
              <div class="text-end">
                <p class="font-semibold text-default">
                  {{ formatCurrency(getItemAmounts(item).total) }}
                </p>
              </div>
              <UButton
                variant="ghost"
                color="error"
                icon="i-lucide-trash-2"
                :aria-label="t('common.delete')"
                size="sm"
                @click="removeItem(index)"
              />
            </div>
          </div>
        </UCard>

        <!-- Notes -->
        <UCard>
          <template #header>
            <h3 class="font-semibold text-default">
              {{ t('invoice.notes') }}
            </h3>
          </template>

          <div class="space-y-4">
            <UFormField :label="t('invoice.publicNotes')">
              <UTextarea
                v-model="form.public_notes"
                :rows="2"
                :placeholder="t('invoice.publicNotesPlaceholder')"
              />
            </UFormField>

            <UFormField :label="t('invoice.internalNotes')">
              <UTextarea
                v-model="form.internal_notes"
                :rows="2"
                :placeholder="t('invoice.internalNotesPlaceholder')"
              />
            </UFormField>
          </div>
        </UCard>
      </div>

      <!-- Right column - Summary -->
      <div class="space-y-6">
        <UCard>
          <template #header>
            <h3 class="font-semibold text-default">
              {{ t('invoice.summary') }}
            </h3>
          </template>

          <div class="space-y-3">
            <div class="flex justify-between">
              <span class="text-subtle">{{ t('invoice.subtotal') }}</span>
              <span class="font-medium">{{ formatCurrency(totals.subtotal) }}</span>
            </div>
            <div
              v-if="totals.discount > 0"
              class="flex justify-between"
            >
              <span class="text-subtle">{{ t('invoice.discount') }}</span>
              <span class="font-medium text-success-accent">-{{ formatCurrency(totals.discount) }}</span>
            </div>
            <div class="flex justify-between">
              <span class="text-subtle">{{ t('invoice.tax') }}</span>
              <span class="font-medium">{{ formatCurrency(totals.tax) }}</span>
            </div>
            <div class="flex justify-between pt-3 border-t border-default">
              <span class="font-semibold text-default">{{ t('invoice.total') }}</span>
              <span class="font-bold text-lg text-default">
                {{ formatCurrency(totals.total) }}
              </span>
            </div>
          </div>

          <div class="mt-6 space-y-3">
            <UButton
              block
              color="primary"
              :loading="isLoading"
              :disabled="!form.patient_id || items.length === 0"
              @click="handleSubmit"
            >
              {{ t('invoice.createDraft') }}
            </UButton>
            <UButton
              block
              variant="outline"
              color="neutral"
              @click="goBack"
            >
              {{ t('common.cancel') }}
            </UButton>
          </div>
        </UCard>
      </div>
    </div>

    <!-- Add Item Modal -->
    <NewInvoiceItemModal
      v-model:open="isItemModalOpen"
      @added="handleItemAdded"
    />

    <!-- Matching Quote Modal (D2/D4) -->
    <UModal
      v-model:open="showMatchingBudgetModal"
      :title="t('invoice.matchingBudget.title')"
      :dismissible="!isLoading"
    >
      <template #body>
        <div class="space-y-3 p-4">
          <p class="text-sm font-medium text-default">
            {{ matchingBudgets.length === 1
              ? t('invoice.matchingBudget.questionSingle', { number: matchingBudgets[0]!.budget_number })
              : t('invoice.matchingBudget.questionMultiple') }}
          </p>
          <p class="text-xs text-subtle">
            {{ t('invoice.matchingBudget.explanation') }}
          </p>

          <div class="space-y-2 text-sm">
            <label
              v-for="match in matchingBudgets"
              :key="match.budget_id"
              class="flex cursor-pointer items-start gap-2.5 rounded-md border border-default px-3 py-2 hover:bg-elevated"
            >
              <input
                type="radio"
                class="mt-1"
                name="new-invoice-matching-budget"
                :checked="selectedMatchingBudgetId === match.budget_id"
                :disabled="isLoading"
                @change="selectedMatchingBudgetId = match.budget_id"
              >
              <div class="min-w-0 flex-1">
                <p class="font-medium text-default">
                  {{ match.budget_number }}
                  <span class="ms-1 text-xs font-normal text-subtle">
                    ({{ t(`budget.status.${match.status}`) }} · {{ formatCurrency(match.total) }})
                  </span>
                </p>
                <p
                  v-if="match.has_installment_match"
                  class="mt-0.5 text-xs text-subtle"
                >
                  {{ t('invoice.matchingBudget.installmentNote') }}
                </p>
              </div>
            </label>

            <label class="flex cursor-pointer items-center gap-2.5 rounded-md border border-default px-3 py-2 hover:bg-elevated">
              <input
                type="radio"
                name="new-invoice-matching-budget"
                :checked="selectedMatchingBudgetId === null"
                :disabled="isLoading"
                @change="selectedMatchingBudgetId = null"
              >
              <span class="text-default">{{ t('invoice.matchingBudget.keepStandalone') }}</span>
            </label>
          </div>
        </div>
      </template>
      <template #footer>
        <div class="flex flex-wrap justify-end gap-2">
          <UButton
            variant="ghost"
            color="neutral"
            :disabled="isLoading"
            @click="showMatchingBudgetModal = false"
          >
            {{ t('common.cancel') }}
          </UButton>
          <UButton
            color="primary"
            :loading="isLoading"
            @click="submitInvoice(selectedMatchingBudget)"
          >
            {{ selectedMatchingBudget
              ? t('invoice.matchingBudget.confirmLink', { number: selectedMatchingBudget.budget_number })
              : t('invoice.matchingBudget.confirmStandalone') }}
          </UButton>
        </div>
      </template>
    </UModal>
  </div>
</template>
