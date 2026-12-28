<script setup lang="ts">
import type {
  BillingSummary,
  NumberingGap,
  OverdueInvoiceList,
  PaymentMethodSummary,
  ProfessionalBillingSummary,
  VatSummaryItem
} from '~~/app/types'
import type { InvoiceAgingBucket, IssuedTrendPoint } from '../../composables/useReports'
import { PERMISSIONS } from '~~/app/config/permissions'
import { parseDateOnly, toISODate } from '~~/app/utils/wallClock'
import { intlLocale } from '~~/app/utils/intlLocale'
import { periodFromQuery } from '../../composables/reportPeriod'

const { t, locale } = useI18n()
const { can } = usePermissions()
const router = useRouter()
const {
  fetchBillingSummary,
  fetchOverdueInvoices,
  fetchByPaymentMethod,
  fetchBillingByProfessional,
  fetchVatSummary,
  fetchNumberingGaps,
  fetchInvoiceAging,
  fetchIssuedTrend,
  formatCurrency,
  getPaymentMethodLabel,
  fetchFailed,
  resetFetchFailed
} = useReports()

// State
const isLoading = ref(false)
const summary = ref<BillingSummary | null>(null)
const overdueList = ref<OverdueInvoiceList>({ data: [], total: 0, total_balance_due: 0 })
const overdueInvoices = computed(() => overdueList.value.data)
const paymentMethods = ref<PaymentMethodSummary[]>([])
const professionals = ref<ProfessionalBillingSummary[]>([])
const vatSummary = ref<VatSummaryItem[]>([])
const numberingGaps = ref<NumberingGap[]>([])
const invoiceAging = ref<InvoiceAgingBucket[]>([])
const issuedTrend = ref<IssuedTrendPoint[]>([])

// Date range
const today = new Date()
const firstDayOfMonth = new Date(today.getFullYear(), today.getMonth(), 1)
// A dashboard link carries its period as ?date_from=&date_to=.
const linkedPeriod = periodFromQuery(useRoute().query)
const dateFrom = ref(linkedPeriod?.from ?? toISODate(firstDayOfMonth))
const dateTo = ref(linkedPeriod?.to ?? toISODate(today))

// Quick date range options
const dateRangeOptions = computed(() => [
  { label: t('reports.billing.thisMonth'), value: 'month' },
  { label: t('reports.billing.thisQuarter'), value: 'quarter' },
  { label: t('reports.billing.thisYear'), value: 'year' },
  { label: t('reports.billing.lastMonth'), value: 'last_month' },
  { label: t('reports.billing.lastQuarter'), value: 'last_quarter' },
  { label: t('reports.billing.lastYear'), value: 'last_year' },
  { label: t('reports.scheduling.filters.custom'), value: 'custom' }
])
const selectedRange = ref(linkedPeriod ? 'custom' : 'month')

watch(selectedRange, (range) => {
  const now = new Date()
  let from: Date
  let to: Date

  switch (range) {
    case 'month':
      from = new Date(now.getFullYear(), now.getMonth(), 1)
      to = now
      break
    case 'quarter': {
      const quarter = Math.floor(now.getMonth() / 3)
      from = new Date(now.getFullYear(), quarter * 3, 1)
      to = now
      break
    }
    case 'year':
      from = new Date(now.getFullYear(), 0, 1)
      to = now
      break
    case 'last_month':
      from = new Date(now.getFullYear(), now.getMonth() - 1, 1)
      to = new Date(now.getFullYear(), now.getMonth(), 0)
      break
    case 'last_quarter': {
      const lastQuarter = Math.floor(now.getMonth() / 3) - 1
      const year = lastQuarter < 0 ? now.getFullYear() - 1 : now.getFullYear()
      const q = lastQuarter < 0 ? 3 : lastQuarter
      from = new Date(year, q * 3, 1)
      to = new Date(year, q * 3 + 3, 0)
      break
    }
    case 'last_year':
      from = new Date(now.getFullYear() - 1, 0, 1)
      to = new Date(now.getFullYear() - 1, 11, 31)
      break
    default:
      return
  }

  dateFrom.value = toISODate(from)
  dateTo.value = toISODate(to)
})

// Load all report data
async function loadReports() {
  isLoading.value = true
  resetFetchFailed()

  try {
    const [
      summaryData,
      overdueData,
      paymentMethodsData,
      professionalsData,
      vatData,
      gapsData,
      agingData,
      trendData
    ] = await Promise.all([
      fetchBillingSummary(dateFrom.value, dateTo.value),
      fetchOverdueInvoices(),
      fetchByPaymentMethod(dateFrom.value, dateTo.value),
      fetchBillingByProfessional(dateFrom.value, dateTo.value),
      fetchVatSummary(dateFrom.value, dateTo.value),
      fetchNumberingGaps(),
      can(PERMISSIONS.reports.financialRead) ? fetchInvoiceAging() : Promise.resolve([]),
      can(PERMISSIONS.reports.financialRead)
        ? fetchIssuedTrend(dateFrom.value, dateTo.value)
        : Promise.resolve([])
    ])

    summary.value = summaryData
    overdueList.value = overdueData
    paymentMethods.value = paymentMethodsData
    professionals.value = professionalsData
    vatSummary.value = vatData
    numberingGaps.value = gapsData
    invoiceAging.value = agingData
    issuedTrend.value = trendData
  } catch (e) {
    console.error('Failed to load reports:', e)
  } finally {
    isLoading.value = false
  }
}

// Reload when dates change
watch([dateFrom, dateTo], () => {
  loadReports()
})

onMounted(() => {
  loadReports()
})

// Format date
function formatDate(dateStr: string): string {
  return parseDateOnly(dateStr).toLocaleDateString(intlLocale(locale.value), {
    year: 'numeric',
    month: 'short',
    day: 'numeric'
  })
}

// Get payment method icon
function getPaymentMethodIcon(method: string): string {
  const icons: Record<string, string> = {
    cash: 'i-lucide-banknote',
    card: 'i-lucide-credit-card',
    bank_transfer: 'i-lucide-building-2',
    direct_debit: 'i-lucide-repeat',
    other: 'i-lucide-circle'
  }
  return icons[method] || 'i-lucide-circle'
}

// Navigate to invoice
function goToInvoice(id: string) {
  router.push(`/invoices/${id}`)
}

function goBack() {
  router.push('/reports')
}
</script>

<template>
  <div class="space-y-6">
    <!-- Header -->
    <div class="flex items-center justify-between">
      <div class="flex items-center gap-4">
        <UButton
          variant="ghost"
          color="neutral"
          icon="i-lucide-arrow-left"
          :aria-label="t('common.back')"
          @click="goBack"
        />
        <div>
          <h1 class="text-display text-default">
            {{ t('reports.billing.title') }}
          </h1>
          <p class="text-caption text-subtle">
            {{ t('reports.billing.description') }}
          </p>
        </div>
      </div>
    </div>

    <!-- Date Range Filters -->
    <UCard>
      <div class="flex flex-wrap items-end gap-4">
        <UFormField :label="t('reports.billing.period')">
          <USelectMenu
            v-model="selectedRange"
            :items="dateRangeOptions"
            value-key="value"
            class="w-48"
          />
        </UFormField>

        <UFormField :label="t('reports.billing.from')">
          <UInput
            v-model="dateFrom"
            type="date"
          />
        </UFormField>

        <UFormField :label="t('reports.billing.to')">
          <UInput
            v-model="dateTo"
            type="date"
          />
        </UFormField>

        <UButton
          :loading="isLoading"
          @click="loadReports"
        >
          {{ t('reports.billing.refresh') }}
        </UButton>
      </div>
    </UCard>

    <!-- Loading state -->
    <div
      v-if="isLoading"
      class="flex justify-center py-12"
    >
      <UIcon
        name="i-lucide-loader-2"
        class="h-8 w-8 animate-spin text-primary-accent"
      />
    </div>

    <!-- Load error — never render 0 € / empty charts for a failed read (issue #101). -->
    <UAlert
      v-else-if="fetchFailed"
      icon="i-lucide-triangle-alert"
      color="error"
      variant="subtle"
      :title="t('reports.loadError')"
      :actions="[{
        label: t('common.retry'),
        color: 'error',
        variant: 'soft',
        onClick: () => loadReports()
      }]"
    />

    <template v-else>
      <!-- Summary Cards -->
      <div
        v-if="summary"
        class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4"
      >
        <UCard>
          <div class="text-center">
            <p class="text-caption text-subtle">
              {{ t('reports.billing.totalInvoiced') }}
            </p>
            <p class="text-display text-default">
              {{ formatCurrency(summary.total_invoiced) }}
            </p>
            <p class="text-caption text-subtle">
              {{ summary.invoice_count }} {{ t('reports.billing.invoices') }}
            </p>
          </div>
        </UCard>

        <UCard>
          <div class="text-center">
            <p class="text-caption text-subtle">
              {{ t('reports.billing.totalCollected') }}
            </p>
            <p class="text-display text-default text-success-accent">
              {{ formatCurrency(summary.total_paid) }}
            </p>
            <p class="text-caption text-subtle">
              {{ summary.paid_count }} {{ t('reports.billing.paid') }}
            </p>
          </div>
        </UCard>

        <UCard>
          <div class="text-center">
            <p class="text-caption text-subtle">
              {{ t('reports.billing.pending') }}
            </p>
            <p class="text-display text-default text-warning-accent">
              {{ formatCurrency(summary.total_pending) }}
            </p>
          </div>
        </UCard>

        <UCard>
          <div class="text-center">
            <p class="text-caption text-subtle">
              {{ t('reports.billing.overdue') }}
            </p>
            <p
              class="text-display text-default"
              :class="summary.overdue_count > 0 ? 'text-danger-accent' : 'text-default'"
            >
              {{ summary.overdue_count }}
            </p>
            <p class="text-caption text-subtle">
              {{ t('reports.billing.invoices') }}
            </p>
          </div>
        </UCard>
      </div>

      <!-- Numbering Gaps Alert -->
      <UAlert
        v-if="numberingGaps.length > 0"
        color="warning"
        icon="i-lucide-alert-triangle"
        :title="t('reports.billing.gapsDetected')"
      >
        <template #description>
          <div class="space-y-1">
            <div
              v-for="gap in numberingGaps"
              :key="`${gap.series_prefix}-${gap.year}`"
              class="text-sm"
            >
              {{ gap.series_prefix }}-{{ gap.year }}:
              {{ t('reports.billing.missingNumbers') }}
              <span class="font-mono">{{ gap.missing_numbers.join(', ') }}</span>
            </div>
          </div>
        </template>
      </UAlert>

      <div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <!-- Payment Methods -->
        <UCard>
          <template #header>
            <h3 class="font-semibold text-default">
              {{ t('reports.billing.byPaymentMethod') }}
            </h3>
          </template>

          <div
            v-if="paymentMethods.length > 0"
            class="space-y-3"
          >
            <div
              v-for="pm in paymentMethods"
              :key="pm.payment_method"
              class="flex items-center justify-between"
            >
              <div class="flex items-center gap-2">
                <UIcon
                  :name="getPaymentMethodIcon(pm.payment_method)"
                  class="h-5 w-5 text-subtle"
                />
                <span class="text-muted">
                  {{ getPaymentMethodLabel(pm.payment_method) }}
                </span>
              </div>
              <div class="text-end">
                <p class="font-semibold text-default">
                  {{ formatCurrency(pm.total_amount) }}
                </p>
                <p class="text-caption text-subtle">
                  {{ pm.payment_count }} {{ t('reports.billing.payments') }}
                </p>
              </div>
            </div>
          </div>
          <p
            v-else
            class="text-subtle text-center py-4"
          >
            {{ t('reports.billing.noData') }}
          </p>
        </UCard>

        <!-- VAT Summary -->
        <UCard>
          <template #header>
            <h3 class="font-semibold text-default">
              {{ t('reports.billing.vatSummary') }}
            </h3>
          </template>

          <div
            v-if="vatSummary.length > 0"
            class="overflow-x-auto"
          >
            <table class="min-w-full divide-y divide-[var(--color-border-subtle)]">
              <thead>
                <tr>
                  <th class="px-3 py-2 text-start text-xs font-medium text-subtle uppercase">
                    {{ t('reports.billing.vatType') }}
                  </th>
                  <th class="px-3 py-2 text-end text-xs font-medium text-subtle uppercase">
                    {{ t('reports.billing.base') }}
                  </th>
                  <th class="px-3 py-2 text-end text-xs font-medium text-subtle uppercase">
                    {{ t('reports.billing.tax') }}
                  </th>
                  <th class="px-3 py-2 text-end text-xs font-medium text-subtle uppercase">
                    {{ t('invoice.total') }}
                  </th>
                </tr>
              </thead>
              <tbody class="divide-y divide-[var(--color-border-subtle)]">
                <tr
                  v-for="vat in vatSummary"
                  :key="vat.vat_type_id || 'exempt'"
                >
                  <td class="px-3 py-2 text-sm text-muted">
                    {{ vat.vat_name }} ({{ vat.vat_rate }}%)
                  </td>
                  <td class="px-3 py-2 text-sm text-end text-muted">
                    {{ formatCurrency(vat.base_amount) }}
                  </td>
                  <td class="px-3 py-2 text-sm text-end text-muted">
                    {{ formatCurrency(vat.tax_amount) }}
                  </td>
                  <td class="px-3 py-2 text-sm text-end font-medium text-default">
                    {{ formatCurrency(vat.total_amount) }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p
            v-else
            class="text-subtle text-center py-4"
          >
            {{ t('reports.billing.noData') }}
          </p>
        </UCard>

        <!-- Billing by Professional -->
        <UCard>
          <template #header>
            <h3 class="font-semibold text-default">
              {{ t('reports.billing.byProfessional') }}
            </h3>
          </template>

          <div
            v-if="professionals.length > 0"
            class="space-y-3"
          >
            <div
              v-for="prof in professionals"
              :key="prof.professional_id"
              class="flex items-center justify-between"
            >
              <div class="flex items-center gap-2">
                <UAvatar
                  :alt="prof.professional_name"
                  size="sm"
                />
                <span class="text-muted">
                  {{ prof.professional_name }}
                </span>
              </div>
              <div class="text-end">
                <p class="font-semibold text-default">
                  {{ formatCurrency(prof.total_invoiced) }}
                </p>
                <p class="text-caption text-subtle">
                  {{ prof.invoice_count }} {{ t('reports.billing.invoices') }}
                </p>
              </div>
            </div>
          </div>
          <p
            v-else
            class="text-subtle text-center py-4"
          >
            {{ t('reports.billing.noData') }}
          </p>
        </UCard>

        <!-- Overdue Invoices -->
        <UCard>
          <template #header>
            <div class="flex items-center justify-between">
              <h3 class="font-semibold text-default">
                {{ t('reports.billing.overdueInvoices') }}
              </h3>
              <UBadge
                v-if="overdueList.total > 0"
                color="error"
              >
                {{ overdueList.total }}
              </UBadge>
            </div>
          </template>

          <p
            v-if="overdueInvoices.length < overdueList.total"
            class="text-caption text-subtle mb-2"
          >
            {{ t('reports.billing.overdueShowing', { shown: overdueInvoices.length, total: overdueList.total }) }}
          </p>

          <div
            v-if="overdueInvoices.length > 0"
            class="divide-y divide-[var(--color-border-subtle)] max-h-80 overflow-y-auto"
          >
            <div
              v-for="inv in overdueInvoices"
              :key="inv.id"
              class="py-3 hover:bg-surface-muted cursor-pointer"
              @click="goToInvoice(inv.id)"
            >
              <div class="flex justify-between items-start">
                <div>
                  <p class="font-medium text-default">
                    {{ inv.invoice_number }}
                  </p>
                  <p class="text-caption text-subtle">
                    {{ inv.patient_name }}
                  </p>
                </div>
                <div class="text-end">
                  <p class="font-semibold text-danger-accent">
                    {{ formatCurrency(inv.balance_due) }}
                  </p>
                  <p class="text-xs text-danger-accent">
                    {{ inv.days_overdue }} {{ t('reports.billing.daysOverdue') }}
                  </p>
                </div>
              </div>
              <p class="text-xs text-subtle mt-1">
                {{ t('invoice.dueDate') }}: {{ formatDate(inv.due_date) }}
              </p>
            </div>
          </div>
          <div
            v-else
            class="text-center py-8"
          >
            <UIcon
              name="i-lucide-check-circle"
              class="h-12 w-12 text-success-accent mx-auto mb-2"
            />
            <p class="text-subtle">
              {{ t('reports.billing.noOverdue') }}
            </p>
          </div>
        </UCard>

        <!-- Invoice aging (invoice axis only — not the earned-paid card) -->
        <UCard v-if="can(PERMISSIONS.reports.financialRead)">
          <template #header>
            <h3 class="font-semibold text-default">
              {{ t('reports.billing.invoiceAging') }}
            </h3>
          </template>
          <p class="text-caption text-subtle mb-3">
            {{ t('reports.billing.invoiceAgingDescription') }}
          </p>

          <div
            v-if="invoiceAging.some(b => b.count > 0)"
            class="space-y-3"
          >
            <div
              v-for="bucket in invoiceAging"
              :key="bucket.label"
              class="flex items-center justify-between"
            >
              <span class="text-muted">
                {{ bucket.label === 'not_due' ? t('reports.billing.notDue') : bucket.label }}
              </span>
              <div class="text-end">
                <p class="font-semibold text-default">
                  {{ formatCurrency(bucket.total) }}
                </p>
                <p class="text-caption text-subtle">
                  {{ bucket.count }} {{ t('reports.billing.invoices') }}
                </p>
              </div>
            </div>
          </div>
          <p
            v-else
            class="text-subtle text-center py-4"
          >
            {{ t('reports.billing.noData') }}
          </p>
        </UCard>

        <!-- Issued trend -->
        <UCard v-if="can(PERMISSIONS.reports.financialRead)">
          <template #header>
            <h3 class="font-semibold text-default">
              {{ t('reports.billing.issuedTrend') }}
            </h3>
          </template>

          <div
            v-if="issuedTrend.length > 0"
            class="space-y-3"
          >
            <div
              v-for="point in issuedTrend"
              :key="point.month"
              class="flex items-center justify-between"
            >
              <span
                class="text-muted"
                dir="ltr"
              >{{ point.month }}</span>
              <div class="text-end">
                <p class="font-semibold text-default">
                  {{ formatCurrency(point.total) }}
                </p>
                <p class="text-caption text-subtle">
                  {{ point.count }} {{ t('reports.billing.invoices') }}
                </p>
              </div>
            </div>
          </div>
          <p
            v-else
            class="text-subtle text-center py-4"
          >
            {{ t('reports.billing.noData') }}
          </p>
        </UCard>
      </div>
    </template>
  </div>
</template>
