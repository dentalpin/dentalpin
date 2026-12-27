<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { formatConversion } from '../../composables/useRecalls'
import type { Recall, RecallDashboardStats, RecallStatus, RecallReason, RecallPriority } from '../../composables/useRecalls'
import { PERMISSIONS } from '~~/app/config/permissions'
import { clinicToday } from '~~/app/utils/wallClock'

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
const month = ref<string>(String(route.query.month ?? defaultMonthIso()))
const reason = ref<RecallReason | typeof ANY>((route.query.reason as RecallReason) ?? ANY)
const status = ref<RecallStatus | 'to_call' | typeof ANY>(
  (route.query.status as RecallStatus | 'to_call') ?? 'to_call'
)
const priority = ref<RecallPriority | typeof ANY>((route.query.priority as RecallPriority) ?? ANY)
const overdue = ref<boolean>(route.query.overdue === 'true')
const patientId = ref<string | undefined>((route.query.patient_id as string) || undefined)

const stats = ref<RecallDashboardStats | null>(null)

const items = ref<Recall[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(50)
const isLoading = ref(false)

function defaultMonthIso(): string {
  return `${clinicToday(currentClinic.value?.timezone).slice(0, 7)}-01`
}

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
    month: overdue.value ? undefined : month.value || undefined,
    reason: reason.value === ANY ? undefined : reason.value || undefined,
    status: status.value === ANY ? undefined : status.value || undefined,
    priority: priority.value === ANY ? undefined : priority.value || undefined,
    overdue: overdue.value || undefined,
    patient_id: patientId.value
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
watch([month, reason, status, priority, overdue, patientId], () => {
  router.replace({
    query: {
      month: month.value,
      ...(reason.value && reason.value !== ANY ? { reason: reason.value } : {}),
      status: status.value,
      ...(priority.value && priority.value !== ANY ? { priority: priority.value } : {}),
      ...(overdue.value ? { overdue: 'true' } : {}),
      ...(patientId.value ? { patient_id: patientId.value } : {})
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
      <UCard :ui="{ body: 'p-2' }">
        <div class="text-h2 tnum">
          {{ stats.due_this_week }}
        </div>
        <div class="text-caption text-subtle">
          {{ t('recalls.counters.due_this_week') }}
        </div>
      </UCard>
      <UCard :ui="{ body: 'p-2' }">
        <div class="text-h2 tnum">
          {{ overdue ? total : stats.overdue }}
        </div>
        <div class="text-caption text-subtle">
          {{ t('recalls.counters.overdue') }}
        </div>
      </UCard>
      <UCard :ui="{ body: 'p-2' }">
        <div class="text-h2 tnum">
          {{ stats.scheduled_this_month }}
        </div>
        <div class="text-caption text-subtle">
          {{ t('recalls.counters.scheduled_this_month') }}
        </div>
      </UCard>
      <UCard :ui="{ body: 'p-2' }">
        <div class="text-h2 tnum">
          {{ formatConversion(stats.conversion_rate) }}
        </div>
        <div class="text-caption text-subtle">
          {{ t('recalls.counters.conversion_rate') }}
        </div>
      </UCard>
    </section>

    <section class="grid grid-cols-2 sm:grid-cols-5 gap-2">
      <UFormField
        :label="t('recalls.filters.month')"
        class="col-span-2 sm:col-span-1"
      >
        <MonthPickerDropdown
          :model-value="overdue ? '' : month"
          clearable
          :disabled="overdue"
          @update:model-value="month = $event"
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
      <UFormField :label="t('recalls.filters.status')">
        <USelectMenu
          v-model="status"
          :items="statusOptions"
          value-key="value"
          label-key="label"
        />
      </UFormField>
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
