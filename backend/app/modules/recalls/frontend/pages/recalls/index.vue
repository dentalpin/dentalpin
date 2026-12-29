<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import type { Recall, RecallDashboardStats, RecallStatus, RecallReason, RecallPriority } from '../../composables/useRecalls'
import { PERMISSIONS } from '~~/app/config/permissions'
import { clinicToday, parseDateOnly, toISODate } from '~~/app/utils/wallClock'
import { intlLocale } from '~~/app/utils/intlLocale'

definePageMeta({ middleware: ['auth'] })

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()
const recallsApi = useRecalls()
const { currentClinic } = useClinic()
const { can } = usePermissions()

if (!can(PERMISSIONS.recalls.read)) {
  await navigateTo('/')
}

// Sentinel for "Any" — Reka UI's SelectItem rejects empty-string
// values (reserves them for the placeholder state). We round-trip
// this token through the dropdown and normalise to undefined on the
// API call. Same pattern used by `AppointmentModal` for unassigned
// cabinets (#51).
const ANY = '__any__'

// Filters from query string.
const month = ref<string>(String(route.query.month ?? (route.query.patient_id ? '' : defaultMonthIso())))
const reason = ref<RecallReason | typeof ANY>((route.query.reason as RecallReason) ?? ANY)
const status = ref<RecallStatus | 'to_call' | typeof ANY>(
  (route.query.status as RecallStatus | 'to_call') ?? (route.query.patient_id ? ANY : 'to_call')
)
const priority = ref<RecallPriority | typeof ANY>((route.query.priority as RecallPriority) ?? ANY)
const overdue = ref<boolean>(route.query.overdue === 'true')
const patientId = ref<string | undefined>((route.query.patient_id as string) || undefined)

const showClosed = ref(route.query.closed === '1' || (!!route.query.patient_id && !route.query.status))
const dueFrom = ref<string | undefined>((route.query.due_from as string) || undefined)
const dueTo = ref<string | undefined>((route.query.due_to as string) || undefined)
type ContactCard = 'week' | 'month' | 'overdue' | 'next'
const selectedCard = ref<ContactCard | null>(null)
let cardFilters = ''

const cards = computed(() => [
  { id: 'week' as const, count: stats.value?.due_this_week, label: 'due_this_week', subtitle: 'exactDay' },
  { id: 'month' as const, count: stats.value?.due_this_month, label: 'due_this_month', subtitle: 'includesUndated' },
  { id: 'overdue' as const, count: stats.value?.overdue, label: 'overdue' },
  { id: 'next' as const, count: stats.value?.due_next_month, label: 'due_next_month' }
])

function applyCard(card: ContactCard) {
  const today = parseDateOnly(clinicToday(currentClinic.value?.timezone))
  reason.value = ANY
  priority.value = ANY
  patientId.value = undefined
  status.value = 'to_call'
  showClosed.value = false
  overdue.value = card === 'overdue'
  dueFrom.value = undefined
  dueTo.value = undefined
  month.value = ''
  if (card === 'week') {
    const monday = new Date(today)
    monday.setDate(today.getDate() - (today.getDay() + 6) % 7)
    const sunday = new Date(monday)
    sunday.setDate(monday.getDate() + 6)
    dueFrom.value = toISODate(monday)
    dueTo.value = toISODate(sunday)
  } else if (card !== 'overdue') {
    month.value = toISODate(new Date(today.getFullYear(), today.getMonth() + (card === 'next' ? 1 : 0), 1))
  }
  selectedCard.value = card
  cardFilters = JSON.stringify(filterParams())
}

function changeMonth(value: string) {
  dueFrom.value = undefined
  dueTo.value = undefined
  month.value = value
}

const stats = ref<RecallDashboardStats | null>(null)

const items = ref<Recall[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(50)
const isLoading = ref(false)

function defaultMonthIso(): string {
  return `${clinicToday(currentClinic.value?.timezone).slice(0, 7)}-01`
}

const conversionMonthLabel = computed(() => new Intl.DateTimeFormat(intlLocale(locale.value), {
  month: 'long', year: 'numeric'
}).format(parseDateOnly((!overdue.value && month.value) || defaultMonthIso())))

const conversionRateLabel = computed(() => stats.value?.conversion_rate == null
  ? '–'
  : new Intl.NumberFormat(intlLocale(locale.value), { style: 'percent', maximumFractionDigits: 0 }).format(stats.value.conversion_rate))

const reasonOptions = computed(() => [
  { value: ANY, label: t('recalls.filters.any') },
  ...(['hygiene', 'checkup', 'ortho_review', 'implant_review', 'post_op', 'treatment_followup', 'other'] as RecallReason[]).map(r => ({
    value: r,
    label: t(`recalls.reasons.${r}`)
  }))
])

const statusOptions = computed(() => [
  { value: 'to_call', label: t('recalls.filters.toCall') },
  { value: ANY, label: t('recalls.filters.any') },
  ...(['pending', 'contacted_no_answer', 'contacted_scheduled', 'contacted_declined', 'done', 'cancelled', 'needs_review'] as RecallStatus[]).map(s => ({
    value: s,
    label: t(`recalls.status.${s}`)
  }))
])

const priorityOptions = computed(() => [
  { value: ANY, label: t('recalls.filters.any') },
  ...(['low', 'normal', 'high'] as RecallPriority[]).map(p => ({
    value: p,
    label: t(`recalls.priority.${p}`)
  }))
])

// One source for the list and the CSV export, so the file always holds
// the rows on screen (#1551: the export dropped ``patient_id``).
function filterParams(): Record<string, unknown> {
  return {
    month: overdue.value || dueFrom.value || dueTo.value ? undefined : month.value || undefined,
    due_from: dueFrom.value,
    due_to: dueTo.value,
    reason: reason.value === ANY ? undefined : reason.value || undefined,
    status: status.value === ANY ? undefined : status.value || undefined,
    priority: priority.value === ANY ? undefined : priority.value || undefined,
    overdue: overdue.value || undefined,
    patient_id: patientId.value,
    exclude_closed: status.value === ANY && !showClosed.value ? true : undefined,
    include_archived_patients: patientId.value ? true : undefined,
    include_do_not_contact: patientId.value ? true : undefined
  }
}

// ``quiet`` keeps the rows mounted (no skeleton) so a row action does
// not collapse the other rows' open attempt lists or popovers.
async function load({ quiet = false }: { quiet?: boolean } = {}) {
  if (!quiet) isLoading.value = true
  try {
    const filters: Record<string, unknown> = {
      ...filterParams(),
      page: page.value,
      page_size: pageSize.value
    }
    const [list, dash] = await Promise.all([
      recallsApi.list(filters),
      recallsApi.dashboardStats(overdue.value ? undefined : month.value)
    ])
    items.value = list.data
    total.value = list.total
    stats.value = dash.data
    // The last row of the last page left the filter: step back.
    if (list.data.length === 0 && page.value > 1 && list.total > 0) {
      page.value = Math.ceil(list.total / pageSize.value)
    }
  } finally {
    if (!quiet) isLoading.value = false
  }
}

onMounted(() => load())
watch(page, () => load())

const rangeFrom = computed(() => (total.value ? (page.value - 1) * pageSize.value + 1 : 0))
const rangeTo = computed(() => (page.value - 1) * pageSize.value + items.value.length)

// A new filter starts from page 1; the page watcher reloads when it moves.
watch([month, reason, status, priority, overdue, patientId, dueFrom, dueTo, showClosed], () => {
  if (JSON.stringify(filterParams()) !== cardFilters) selectedCard.value = null
  router.replace({
    query: {
      month: month.value,
      ...(reason.value && reason.value !== ANY ? { reason: reason.value } : {}),
      status: status.value,
      ...(priority.value && priority.value !== ANY ? { priority: priority.value } : {}),
      ...(overdue.value ? { overdue: 'true' } : {}),
      ...(patientId.value ? { patient_id: patientId.value } : {}),
      ...(dueFrom.value ? { due_from: dueFrom.value } : {}),
      ...(dueTo.value ? { due_to: dueTo.value } : {}),
      ...(status.value === ANY && showClosed.value ? { closed: '1' } : {})
    }
  })
  if (page.value === 1) load()
  else page.value = 1
})

function onChanged(updated: Recall) {
  const idx = items.value.findIndex(r => r.id === updated.id)
  // GET /recalls/{id} carries no patient brief; keep the row's own.
  if (idx >= 0) items.value[idx] = { ...items.value[idx], ...updated, patient: updated.patient ?? items.value[idx]?.patient }
  // Re-read the current page and the stats: a row that left the filter
  // (snoozed, cancelled, contacted) shifts the rows behind it, so the
  // page and the total would otherwise go stale.
  load({ quiet: true }).catch(() => { /* ignore */ })
}

const api = useApi()
const isExporting = ref(false)

async function downloadCsv() {
  if (isExporting.value) return
  isExporting.value = true
  try {
    // The file writes reason / priority / status in the viewer's language,
    // as the list shows them.
    const path = recallsApi.exportCsvUrl(filterParams(), locale.value)
    const res = await api.raw(path)
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const blob = await res.blob()
    const blobUrl = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = blobUrl
    a.download = 'recalls.csv'
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(blobUrl)
  } finally {
    isExporting.value = false
  }
}
</script>

<template>
  <div class="container mx-auto p-4 space-y-4">
    <header class="flex items-center justify-between gap-2 flex-wrap">
      <h1 class="text-h1">
        {{ t('recalls.callList') }}
      </h1>
      <UButton
        icon="i-lucide-download"
        size="sm"
        variant="soft"
        :loading="isExporting"
        @click="downloadCsv"
      >
        {{ t('recalls.actions.exportCsv') }}
      </UButton>
    </header>

    <section
      v-if="stats"
      class="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center"
    >
      <button
        v-for="card in cards"
        :key="card.id"
        type="button"
        :data-recall-card="card.id"
        :aria-pressed="selectedCard === card.id"
        class="rounded-lg border p-3 cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        :class="selectedCard === card.id ? 'border-primary bg-primary/10' : 'border-default bg-default hover:bg-elevated'"
        @click="applyCard(card.id)"
      >
        <span class="block text-h2 tnum">{{ card.count }}</span>
        <span class="block text-caption">{{ t(`recalls.counters.${card.label}`) }}</span>
        <span
          v-if="card.subtitle"
          class="block text-caption text-subtle"
        >{{ t(`recalls.counters.${card.subtitle}`) }}</span>
      </button>
    </section>

    <p
      v-if="stats"
      class="text-caption text-subtle"
      data-recall-conversion
    >
      {{ t('recalls.conversionMonth', { month: conversionMonthLabel, rate: conversionRateLabel }) }}
    </p>

    <section class="grid grid-cols-2 sm:grid-cols-5 gap-2">
      <UFormField
        :label="t('recalls.filters.month')"
        class="col-span-2 sm:col-span-1"
      >
        <MonthPickerDropdown
          :model-value="overdue ? '' : month"
          clearable
          :disabled="overdue"
          @update:model-value="changeMonth($event)"
        />
      </UFormField>
      <UFormField :label="t('recalls.filters.reason')">
        <USelectMenu
          v-model="reason"
          :items="reasonOptions"
          value-key="value"
          label-key="label"
        />
      </UFormField>
      <div>
        <UFormField :label="t('recalls.filters.status')">
          <USelectMenu
            v-model="status"
            :items="statusOptions"
            value-key="value"
            label-key="label"
          />
        </UFormField>
        <USwitch
          :model-value="status === ANY && showClosed"
          :disabled="status !== ANY"
          :label="t('recalls.filters.showClosed')"
          :aria-label="t('recalls.filters.showClosed')"
          class="mt-2"
          @update:model-value="showClosed = $event"
        />
      </div>
      <UFormField :label="t('recalls.filters.priority')">
        <USelectMenu
          v-model="priority"
          :items="priorityOptions"
          value-key="value"
          label-key="label"
        />
      </UFormField>
      <UFormField :label="t('recalls.filters.overdue')">
        <USwitch v-model="overdue" />
      </UFormField>
    </section>

    <p
      v-if="dueFrom || dueTo"
      class="text-caption text-subtle"
    >
      {{ dueFrom }} – {{ dueTo }}
    </p>

    <RecallList
      :items="items"
      :is-loading="isLoading"
      @changed="onChanged"
    />

    <div
      v-if="total > 0"
      class="flex flex-col items-center gap-2"
    >
      <p class="text-caption text-subtle tnum">
        {{ t('recalls.showingRange', { from: rangeFrom, to: rangeTo, total }) }}
      </p>
      <UPagination
        v-if="total > pageSize"
        v-model:page="page"
        :total="total"
        :items-per-page="pageSize"
      />
    </div>
  </div>
</template>
