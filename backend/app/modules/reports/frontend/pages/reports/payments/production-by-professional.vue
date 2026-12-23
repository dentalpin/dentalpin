<script setup lang="ts">
import { PERMISSIONS } from '~~/app/config/permissions'
import type { ApiResponse } from '~~/app/types'
import { intlLocale } from '~~/app/utils/intlLocale'
import { clinicNow, parseDateOnly, toISODate } from '~~/app/utils/wallClock'

definePageMeta({ middleware: 'auth' })

interface ProductionEntry {
  id: string
  performed_date: string
  patient_name: string | null
  treatment_name: string | null
  session_description: string | null
  teeth: number[]
  amount: string
  invoice_status: 'invoiced' | 'paid' | null
}

interface ProductionGroup {
  professional_id: string | null
  professional_name: string | null
  total: string
  treatments: Array<{ catalog_item_id: string | null, treatment_name: string | null, total: string }>
  entries: ProductionEntry[]
}

interface ProductionReport {
  date_from: string
  date_to: string
  total: string
  professionals: ProductionGroup[]
}

const sortFields = ['date', 'patient', 'amount'] as const
type SortField = typeof sortFields[number]
type SortOrder = 'asc' | 'desc'

function defaultOrder(field: SortField): SortOrder {
  return field === 'amount' ? 'desc' : 'asc'
}

const endpoint = '/api/v1/reports/payments/production-by-professional'
const route = useRoute()
const router = useRouter()
const { t, locale } = useI18n()
const { currentClinic } = useClinic()
const { can, isAdmin } = usePermissions()
const api = useApi()
const permitted = computed(() => isAdmin.value && can(PERMISSIONS.reports.budgetsRead))
const today = clinicNow(currentClinic.value?.timezone)
const monthStart = new Date(today.getFullYear(), today.getMonth(), 1)
const validDate = (value: unknown) => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
const from = ref(validDate(route.query.from) ? String(route.query.from) : toISODate(monthStart))
const to = ref(validDate(route.query.to) ? String(route.query.to) : toISODate(today))
const professional = ref('all')
const sort = ref(sortFields.find(field => field === route.query.sort) ?? 'date')
const order = ref<SortOrder>(
  route.query.order === 'asc' || route.query.order === 'desc' ? route.query.order : defaultOrder(sort.value)
)
const appliedSort = shallowRef({ sort: sort.value, order: order.value })
const sortOptions = computed(() => sortFields.map(value => ({
  value,
  label: t(`productionReport.${value}`)
})))

function changeSort(field: SortField) {
  sort.value = field
  order.value = defaultOrder(field)
}

function directionLabel(direction: SortOrder) {
  return t(direction === 'asc' ? 'productionReport.ascending' : 'productionReport.descending')
}
const professionalNames = shallowRef(new Map<string, string | null>())
const report = shallowRef<ProductionReport>()
const loading = ref(false)
const exporting = ref(false)
const loadFailed = ref(false)
const exportFailed = ref(false)
const invalidRange = computed(() => !from.value || !to.value || from.value > to.value)

function groupLabel(group: ProductionGroup): string {
  if (!group.professional_id) return t('productionReport.unassigned')
  return group.professional_name || t('productionReport.unknownProfessional')
}

const options = computed(() => [
  { value: 'all', label: t('productionReport.allProfessionals') },
  { value: 'unassigned', label: t('productionReport.unassigned') },
  ...Array.from(professionalNames.value, ([value, name]) => ({
    value,
    label: name || t('productionReport.unknownProfessional')
  }))
])
const groups = computed(() => (report.value?.professionals ?? []).filter(group =>
  professional.value === 'all' || professional.value === (group.professional_id ?? 'unassigned')
))
const total = computed(() => professional.value === 'all' ? report.value?.total : groups.value[0]?.total ?? '0')

function formatDay(value: string): string {
  return parseDateOnly(value).toLocaleDateString(intlLocale(locale.value), { dateStyle: 'medium' })
}

async function loadReport(updateUrl = false) {
  if (!permitted.value || invalidRange.value || loading.value) return
  loading.value = true
  loadFailed.value = false
  exportFailed.value = false
  const sortQuery = { sort: sort.value, order: order.value }
  try {
    const { data } = await api.get<ApiResponse<ProductionReport>>(endpoint, {
      query: { date_from: from.value, date_to: to.value, locale: locale.value, ...sortQuery },
      errorToast: false
    })
    const names = new Map(professionalNames.value)
    for (const group of data.professionals) {
      if (group.professional_id) names.set(group.professional_id, group.professional_name)
    }
    professionalNames.value = names
    report.value = data
    appliedSort.value = sortQuery
    if (updateUrl) {
      await router.replace({
        query: { ...route.query, from: data.date_from, to: data.date_to, ...sortQuery }
      })
    }
  } catch {
    report.value = undefined
    loadFailed.value = true
  } finally {
    loading.value = false
  }
}

async function exportCsv() {
  if (!report.value || exporting.value) return
  exporting.value = true
  exportFailed.value = false
  const { date_from, date_to } = report.value
  const decimal = new Intl.NumberFormat(intlLocale(locale.value)).formatToParts(1.5)
    .find(part => part.type === 'decimal')?.value === ','
  const query = new URLSearchParams({
    date_from,
    date_to,
    format: 'csv',
    locale: locale.value,
    separator: decimal ? ';' : ',',
    decimal_separator: decimal ? ',' : '.',
    ...appliedSort.value
  })
  if (professional.value !== 'all') query.set('professional_id', professional.value)
  try {
    const response = await api.raw(`${endpoint}?${query}`)
    if (!response.ok) throw new Error('Production CSV request failed')
    const url = URL.createObjectURL(await response.blob())
    const link = document.createElement('a')
    link.href = url
    link.download = `production-by-professional-${date_from}_${date_to}.csv`
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch {
    exportFailed.value = true
  } finally {
    exporting.value = false
  }
}

function printReport() {
  window.print()
}

onMounted(() => loadReport())
</script>

<template>
  <div class="production-report mx-auto max-w-6xl space-y-5 p-4 md:p-6">
    <div class="print:hidden">
      <UButton
        to="/reports/payments"
        icon="i-lucide-arrow-left"
        color="neutral"
        variant="ghost"
        size="sm"
        class="-ms-2"
      >
        {{ t('payments.reports.title') }}
      </UButton>
    </div>

    <header class="flex flex-wrap items-end justify-between gap-3">
      <h1 class="text-display text-default">
        {{ t('productionReport.title') }}
      </h1>
      <div
        v-if="report && permitted"
        class="flex flex-wrap gap-2 print:hidden"
      >
        <UButton
          color="neutral"
          variant="outline"
          icon="i-lucide-download"
          :loading="exporting"
          :disabled="loading"
          @click="exportCsv"
        >
          {{ t('productionReport.export') }}
        </UButton>
        <UButton
          color="neutral"
          variant="outline"
          icon="i-lucide-printer"
          :disabled="loading"
          @click="printReport"
        >
          {{ t('productionReport.print') }}
        </UButton>
      </div>
    </header>

    <UAlert
      v-if="!permitted"
      color="warning"
      variant="subtle"
      :title="t('productionReport.forbidden')"
    />

    <template v-else>
      <form
        class="grid grid-cols-2 items-end gap-3 rounded-lg border border-default bg-surface p-4 lg:grid-cols-[minmax(9rem,1fr)_auto_auto_minmax(9rem,auto)_auto] print:hidden"
        @submit.prevent="loadReport(true)"
      >
        <UFormField
          class="col-span-2 lg:col-span-1"
          :label="t('productionReport.professional')"
        >
          <USelect
            v-model="professional"
            :items="options"
            class="w-full"
            :disabled="loading"
          />
        </UFormField>
        <UFormField :label="t('productionReport.from')">
          <UInput
            v-model="from"
            type="date"
            class="w-full"
            required
            :disabled="loading"
          />
        </UFormField>
        <UFormField :label="t('productionReport.to')">
          <UInput
            v-model="to"
            type="date"
            class="w-full"
            required
            :disabled="loading"
          />
        </UFormField>
        <UFormField
          class="col-span-2 lg:col-span-1"
          :label="t('productionReport.sortBy')"
        >
          <div class="flex gap-2">
            <USelect
              :model-value="sort"
              :items="sortOptions"
              class="min-w-0 flex-1"
              :disabled="loading"
              @update:model-value="changeSort"
            />
            <UButton
              :icon="order === 'asc' ? 'i-lucide-arrow-up' : 'i-lucide-arrow-down'"
              :aria-label="directionLabel(order)"
              :title="directionLabel(order)"
              color="neutral"
              variant="outline"
              :disabled="loading"
              @click="order = order === 'asc' ? 'desc' : 'asc'"
            />
          </div>
        </UFormField>
        <UButton
          type="submit"
          class="col-span-2 justify-center lg:col-span-1"
          :disabled="invalidRange"
          :loading="loading"
        >
          {{ t('productionReport.apply') }}
        </UButton>
      </form>

      <UAlert
        v-if="invalidRange"
        color="warning"
        variant="subtle"
        class="print:hidden"
        :title="t('productionReport.invalidRange')"
      />
      <UAlert
        v-if="loadFailed"
        color="error"
        variant="subtle"
        :title="t('productionReport.loadError')"
      />
      <UAlert
        v-if="exportFailed"
        color="error"
        variant="subtle"
        class="print:hidden"
        :title="t('productionReport.exportError')"
      />
      <USkeleton
        v-if="loading && !report"
        class="h-40 w-full"
      />

      <template v-if="report">
        <p class="hidden text-sm print:block">
          {{ t('productionReport.sortedBy', {
            field: t(`productionReport.${appliedSort.sort}`),
            direction: directionLabel(appliedSort.order)
          }) }}
        </p>
        <div class="production-period flex flex-wrap items-center justify-between gap-3 rounded-lg bg-elevated px-4 py-3">
          <p class="text-sm text-muted">
            <time :datetime="report.date_from">{{ formatDay(report.date_from) }}</time>
            –
            <time :datetime="report.date_to">{{ formatDay(report.date_to) }}</time>
          </p>
          <div class="flex items-baseline gap-2">
            <span class="text-sm text-muted">{{ t('productionReport.periodTotal') }}</span>
            <Money
              :value="total"
              strong
              class="text-lg"
            />
          </div>
        </div>

        <EmptyState
          v-if="!groups.length"
          icon="i-lucide-list-checks"
          :title="t('productionReport.empty')"
        />
        <p
          v-else
          class="text-sm text-muted"
        >
          {{ t('productionReport.invoiceHint') }}
        </p>

        <section
          v-for="group in groups"
          :key="group.professional_id ?? 'unassigned'"
          class="production-group overflow-hidden rounded-lg border border-default bg-surface"
        >
          <header class="flex flex-wrap items-baseline justify-between gap-2 px-4 py-3">
            <h2 class="text-h3 font-semibold">
              {{ groupLabel(group) }}
            </h2>
            <div class="flex items-baseline gap-2">
              <span class="text-sm text-muted">{{ t('productionReport.subtotal') }}</span>
              <Money
                :value="group.total"
                strong
              />
            </div>
          </header>

          <table class="production-table w-full table-fixed text-start text-sm">
            <thead>
              <tr class="bg-elevated text-muted">
                <th
                  scope="col"
                  class="w-[15%]"
                >
                  {{ t('productionReport.date') }}
                </th>
                <th
                  scope="col"
                  class="w-[21%]"
                >
                  {{ t('productionReport.patient') }}
                </th>
                <th scope="col">
                  {{ t('productionReport.treatment') }}
                </th>
                <th
                  scope="col"
                  class="w-[9%]"
                >
                  {{ t('productionReport.tooth') }}
                </th>
                <th
                  scope="col"
                  class="w-[14%] text-end"
                >
                  {{ t('productionReport.amount') }}
                </th>
                <th
                  scope="col"
                  class="w-[15%]"
                >
                  {{ t('productionReport.invoice') }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="entry in group.entries"
                :key="entry.id"
                class="border-t border-default"
              >
                <td>
                  <span class="production-cell-label">{{ t('productionReport.date') }}</span>
                  <time :datetime="entry.performed_date">{{ formatDay(entry.performed_date) }}</time>
                </td>
                <td>
                  <span class="production-cell-label">{{ t('productionReport.patient') }}</span>
                  {{ entry.patient_name || '—' }}
                </td>
                <td>
                  <span class="production-cell-label">{{ t('productionReport.treatment') }}</span>
                  {{ entry.session_description || entry.treatment_name || t('productionReport.unknownTreatment') }}
                  <span
                    v-if="entry.session_description && entry.treatment_name && entry.session_description !== entry.treatment_name"
                    class="block text-xs text-muted"
                  >
                    {{ entry.treatment_name }}
                  </span>
                </td>
                <td>
                  <span class="production-cell-label">{{ t('productionReport.tooth') }}</span>
                  {{ entry.teeth.join(', ') || '—' }}
                </td>
                <td class="text-end">
                  <span class="production-cell-label">{{ t('productionReport.amount') }}</span>
                  <Money
                    :value="entry.amount"
                    signed
                  />
                </td>
                <td>
                  <span class="production-cell-label">{{ t('productionReport.invoice') }}</span>
                  {{ entry.invoice_status ? t(`productionReport.${entry.invoice_status}`) : '—' }}
                </td>
              </tr>
            </tbody>
          </table>

          <div class="border-t border-default px-4 py-3">
            <h3 class="mb-2 text-sm font-medium text-muted">
              {{ t('productionReport.treatmentSubtotals') }}
            </h3>
            <dl class="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
              <div
                v-for="(item, index) in group.treatments"
                :key="index"
                class="flex justify-between gap-2"
              >
                <dt>{{ item.treatment_name || t('productionReport.unknownTreatment') }}</dt>
                <dd><Money :value="item.total" /></dd>
              </div>
            </dl>
          </div>
        </section>
      </template>
    </template>
  </div>
</template>

<style>
.production-table th,
.production-table td {
  padding: 0.6rem 1rem;
  overflow-wrap: anywhere;
}
.production-table th:not(.text-end) {
  text-align: start;
}
.production-cell-label {
  display: none;
}

@media screen and (max-width: 639px) {
  .production-table,
  .production-table tbody {
    display: block;
  }
  .production-table thead {
    position: absolute;
    clip-path: inset(50%);
    width: 1px;
    height: 1px;
    overflow: hidden;
  }
  .production-table tbody tr {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.6rem 1rem;
    padding: 0.75rem 1rem;
  }
  .production-table td {
    padding: 0;
    text-align: start;
  }
  .production-cell-label {
    display: block;
    font-size: 0.75rem;
    color: var(--ui-text-muted);
  }
}

@media print {
  body:has(.production-report) {
    background: #fff;
  }
  body:has(.production-report) *:not(.production-report, .production-report *, :has(.production-report)) {
    display: none !important;
  }
  body:has(.production-report) *:has(.production-report) {
    display: block !important;
    overflow: visible !important;
    height: auto !important;
    max-height: none !important;
    width: auto !important;
    margin: 0 !important;
    padding: 0 !important;
    background: transparent !important;
  }
  .production-report {
    max-width: none;
    padding: 0;
  }
  .production-report,
  .production-report * {
    color: #000 !important;
    background: transparent !important;
    border-color: #ccc !important;
  }
  .production-report .production-group {
    overflow: visible;
  }
  .production-report .production-group header {
    break-after: avoid;
  }
  .production-report tr {
    break-inside: avoid;
  }
  .production-table th,
  .production-table td {
    padding: 0.3rem 0.45rem;
  }
}
</style>
