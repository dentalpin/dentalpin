<script setup lang="ts">
import { PERMISSIONS } from '~~/app/config/permissions'
import { errorDetail } from '~~/app/utils/error'
import { intlLocale } from '~~/app/utils/intlLocale'
import {
  useMessageLogs,
  type MessageDirection,
  type MessageLogItem,
  type MessageLogsSummary
} from '../../composables/useMessageLogs'
import {
  canCancelMessage,
  channelIcon,
  formatOriginLabel,
  formatSkipReason,
  formatTemplateLabel,
  needsRetryDuplicateConfirm,
  statusBadgeColor
} from '../../utils/messageFormatting'
import CommunicationMessageDetail from '../timeline/CommunicationMessageDetail.vue'

const props = withDefaults(defineProps<{
  patientId?: string
  syncUrl?: boolean
}>(), {
  patientId: undefined,
  syncUrl: false
})

const { t, te, locale } = useI18n()
const route = useRoute()
const router = useRouter()
const toast = useToast()
const { can } = usePermissions()
const { currentClinic } = useClinicState()
const {
  listLogs,
  getSummary,
  retryMessage,
  cancelMessage
} = useMessageLogs()

const PAGE_SIZE = 20
const ALL_SENTINEL = '__all__'

const canManage = computed(() => can(PERMISSIONS.notifications.logsManage))
const isPatientScoped = computed(() => !!props.patientId)

function queryString(key: string): string {
  const val = route.query[key]
  return typeof val === 'string' ? val : ''
}

const channel = ref<string>(props.syncUrl && queryString('channel') ? queryString('channel') : ALL_SENTINEL)
const statusFilter = ref<string>(props.syncUrl && queryString('status') ? queryString('status') : ALL_SENTINEL)
const templateKey = ref<string>(props.syncUrl && queryString('template_key') ? queryString('template_key') : ALL_SENTINEL)
const dateFrom = ref<string>(props.syncUrl ? queryString('date_from') : '')
const dateTo = ref<string>(props.syncUrl ? queryString('date_to') : '')
const patientSearch = ref<string>(props.syncUrl && !props.patientId ? queryString('q') : '')
const skipCategory = ref<'' | 'consent'>(
  props.syncUrl && queryString('skip_category') === 'consent' ? 'consent' : ''
)
const direction = ref<MessageDirection>(
  props.patientId
    ? 'all'
    : (props.syncUrl && (queryString('direction') === 'inbound' || queryString('direction') === 'all')
        ? queryString('direction') as MessageDirection
        : 'outbound')
)
const page = ref<number>(
  props.syncUrl && Number(queryString('page')) >= 1 ? Math.floor(Number(queryString('page'))) : 1
)

const items = ref<MessageLogItem[]>([])
const total = ref(0)
const summary = ref<MessageLogsSummary | null>(null)
const loading = ref(true)
const loadError = ref(false)
const actingId = ref<string | null>(null)
const selectedMessageId = ref<string | null>(null)

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))

const dateFormatter = computed(() => new Intl.DateTimeFormat(intlLocale(locale.value), {
  dateStyle: 'medium',
  timeStyle: 'short',
  timeZone: currentClinic.value?.timezone
}))

function formatDate(iso: string): string {
  return dateFormatter.value.format(new Date(iso))
}

function statusLabel(status: string): string {
  const key = `notifications.messageDetail.statuses.${status}`
  if (te(key)) return t(key)
  const extra = `notifications.messages.statuses.${status}`
  if (te(extra)) return t(extra)
  return status
}

function channelLabel(ch: string): string {
  const key = `notifications.messageDetail.channels.${ch}`
  return te(key) ? t(key) : ch
}

const channelOptions = computed(() => [
  { label: t('notifications.messages.filters.allChannels'), value: ALL_SENTINEL },
  { label: t('notifications.messages.channels.email'), value: 'email' },
  { label: t('notifications.messages.channels.whatsapp'), value: 'whatsapp' },
  { label: t('notifications.messages.channels.sms'), value: 'sms' },
  { label: t('notifications.messages.channels.push'), value: 'push' }
])

const statusOptions = computed(() => [
  { label: t('notifications.messages.filters.allStatuses'), value: ALL_SENTINEL },
  { label: t('notifications.messages.shortcuts.failed'), value: 'failed' },
  { label: t('notifications.messages.shortcuts.pending'), value: 'pending' },
  { label: t('notifications.messageDetail.statuses.queued'), value: 'queued' },
  { label: t('notifications.messageDetail.statuses.sending'), value: 'sending' },
  { label: t('notifications.messageDetail.statuses.awaiting_manual'), value: 'awaiting_manual' },
  { label: t('notifications.messageDetail.statuses.sent'), value: 'sent' },
  { label: t('notifications.messageDetail.statuses.delivered'), value: 'delivered' },
  { label: t('notifications.messageDetail.statuses.read'), value: 'read' },
  { label: t('notifications.messageDetail.statuses.skipped'), value: 'skipped' }
])

const TEMPLATE_KEYS = [
  'appointment_confirmation',
  'appointment_reminder',
  'appointment_cancelled',
  'budget_sent',
  'budget_accepted',
  'budget_reminder',
  'invoice_sent',
  'recall_reminder',
  'welcome',
  'reply',
  'booking_staff_alert'
]

const templateOptions = computed(() => [
  { label: t('notifications.messages.filters.allTemplates'), value: ALL_SENTINEL },
  ...TEMPLATE_KEYS.map(key => ({
    label: formatTemplateLabel(key, t, te),
    value: key
  }))
])

const directionOptions = computed(() => [
  { label: t('notifications.messages.directions.all'), value: 'all' },
  { label: t('notifications.messages.directions.outbound'), value: 'outbound' },
  { label: t('notifications.messages.directions.inbound'), value: 'inbound' }
])

const hasActiveFilters = computed(() =>
  channel.value !== ALL_SENTINEL
  || statusFilter.value !== ALL_SENTINEL
  || templateKey.value !== ALL_SENTINEL
  || !!dateFrom.value
  || !!dateTo.value
  || (!isPatientScoped.value && !!patientSearch.value.trim())
  || skipCategory.value !== ''
)

const activeShortcut = computed<'all' | 'failed' | 'pending' | 'consent'>(() => {
  if (skipCategory.value === 'consent') return 'consent'
  if (statusFilter.value === 'failed') return 'failed'
  if (statusFilter.value === 'pending') return 'pending'
  if (statusFilter.value === ALL_SENTINEL) return 'all'
  return 'all'
})

function applyShortcut(mode: 'all' | 'failed' | 'pending' | 'consent') {
  page.value = 1
  if (mode === 'all') {
    statusFilter.value = ALL_SENTINEL
    skipCategory.value = ''
  } else if (mode === 'failed') {
    statusFilter.value = 'failed'
    skipCategory.value = ''
  } else if (mode === 'pending') {
    statusFilter.value = 'pending'
    skipCategory.value = ''
  } else {
    statusFilter.value = 'skipped'
    skipCategory.value = 'consent'
  }
}

// A header counter opens the rows it counted: the 30-day counters set the
// date filter to the summary's window (`since`, a clinic day, open-ended),
// "Pending now" has no window and clears it.
function applyCounter(mode: 'failed' | 'pending' | 'consent') {
  applyShortcut(mode)
  dateFrom.value = mode === 'pending' ? '' : (summary.value?.since ?? '')
  dateTo.value = ''
}

function clearFilters() {
  channel.value = ALL_SENTINEL
  statusFilter.value = ALL_SENTINEL
  templateKey.value = ALL_SENTINEL
  dateFrom.value = ''
  dateTo.value = ''
  patientSearch.value = ''
  skipCategory.value = ''
  page.value = 1
}

function syncQueryToUrl() {
  if (!props.syncUrl) return
  const next: Record<string, string> = {}
  if (channel.value !== ALL_SENTINEL) next.channel = channel.value
  if (statusFilter.value !== ALL_SENTINEL) next.status = statusFilter.value
  if (templateKey.value !== ALL_SENTINEL) next.template_key = templateKey.value
  if (dateFrom.value) next.date_from = dateFrom.value
  if (dateTo.value) next.date_to = dateTo.value
  if (!isPatientScoped.value && patientSearch.value.trim()) next.q = patientSearch.value.trim()
  if (skipCategory.value === 'consent') next.skip_category = 'consent'
  if (page.value > 1) next.page = String(page.value)

  const currentKeys = ['channel', 'status', 'template_key', 'date_from', 'date_to', 'q', 'skip_category', 'page']
  const same = currentKeys.every(k => (queryString(k) || '') === (next[k] || ''))
  if (!same) {
    void router.replace({ query: next })
  }
}

let loadSeq = 0

async function loadData(showLoading = true) {
  const req = ++loadSeq
  if (showLoading) loading.value = true
  loadError.value = false
  try {
    const [logsRes, summaryRes] = await Promise.all([
      listLogs({
        page: page.value,
        page_size: PAGE_SIZE,
        patient_id: props.patientId,
        channel: channel.value !== ALL_SENTINEL ? channel.value : undefined,
        status: statusFilter.value !== ALL_SENTINEL ? statusFilter.value : undefined,
        template_key: templateKey.value !== ALL_SENTINEL ? templateKey.value : undefined,
        direction: direction.value,
        date_from: dateFrom.value || undefined,
        date_to: dateTo.value || undefined,
        patient_search: !isPatientScoped.value ? patientSearch.value.trim() || undefined : undefined,
        skip_category: skipCategory.value || undefined
      }),
      getSummary({
        days: 30,
        patient_id: props.patientId,
        direction: direction.value
      })
    ])
    if (req !== loadSeq) return
    items.value = logsRes.data
    total.value = logsRes.total
    summary.value = summaryRes.data
  } catch {
    if (req !== loadSeq) return
    loadError.value = true
  } finally {
    if (req === loadSeq) loading.value = false
  }
}

let searchDebounce: ReturnType<typeof setTimeout> | undefined

watch([channel, statusFilter, templateKey, dateFrom, dateTo, skipCategory, direction], () => {
  if (statusFilter.value !== 'skipped' && skipCategory.value === 'consent') {
    skipCategory.value = ''
  }
  page.value = 1
  syncQueryToUrl()
  void loadData()
})

watch(patientSearch, () => {
  if (isPatientScoped.value) return
  clearTimeout(searchDebounce)
  searchDebounce = setTimeout(() => {
    page.value = 1
    syncQueryToUrl()
    void loadData()
  }, 300)
})

watch(page, () => {
  syncQueryToUrl()
  void loadData()
})

watch(() => [currentClinic.value?.id, props.patientId], () => {
  page.value = 1
  void loadData()
})

onMounted(() => {
  void loadData()
})

onUnmounted(() => {
  clearTimeout(searchDebounce)
})

const pendingRetryConfirm = ref<MessageLogItem | null>(null)

function handleRetry(item: MessageLogItem) {
  if (!canManage.value || actingId.value) return
  if (needsRetryDuplicateConfirm(item)) {
    pendingRetryConfirm.value = item
    return
  }
  void executeRetry(item)
}

async function confirmDuplicateRetry() {
  const item = pendingRetryConfirm.value
  pendingRetryConfirm.value = null
  if (!item) return
  await executeRetry(item)
}

async function executeRetry(item: MessageLogItem) {
  if (!canManage.value || actingId.value) return
  actingId.value = item.id
  try {
    const res = await retryMessage(item.id)
    if (res.data.status === 'skipped') {
      toast.add({
        title: t('notifications.messages.actions.retrySkipped'),
        description: formatSkipReason(res.data.status_reason, t, te),
        color: 'warning'
      })
    } else {
      toast.add({
        title: t('notifications.messages.actions.retrySuccess'),
        color: 'success'
      })
    }
    await loadData(false)
  } catch (e: unknown) {
    toast.add({
      title: t('notifications.messages.actions.retryError'),
      description: errorDetail(e),
      color: 'error'
    })
  } finally {
    actingId.value = null
  }
}

async function handleCancel(item: MessageLogItem) {
  if (!canManage.value || actingId.value) return
  actingId.value = item.id
  try {
    await cancelMessage(item.id)
    toast.add({
      title: t('notifications.messages.actions.cancelSuccess'),
      color: 'success'
    })
    await loadData(false)
  } catch (e: unknown) {
    toast.add({
      title: t('notifications.messages.actions.cancelError'),
      description: errorDetail(e),
      color: 'error'
    })
  } finally {
    actingId.value = null
  }
}

function canRetryRow(item: MessageLogItem): boolean {
  return canManage.value && item.direction === 'outbound' && item.status === 'failed'
}

function canCancelRow(item: MessageLogItem): boolean {
  return canManage.value && canCancelMessage(item)
}
</script>

<template>
  <div
    class="space-y-4"
    data-testid="messages-log-view"
  >
    <!-- Header counters -->
    <div
      v-if="summary"
      class="grid grid-cols-1 sm:grid-cols-3 gap-3"
    >
      <button
        type="button"
        class="rounded-lg border p-3.5 text-start transition-colors"
        :class="activeShortcut === 'failed'
          ? 'border-error bg-error/5'
          : 'border-default bg-surface hover:bg-surface-muted'"
        data-testid="counter-failed"
        @click="applyCounter('failed')"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-medium text-muted">
            {{ t('notifications.messages.counters.failed30d') }}
          </span>
          <UIcon
            name="i-lucide-alert-circle"
            class="h-4 w-4 text-error"
          />
        </div>
        <p class="mt-1 text-2xl font-semibold text-default">
          {{ summary.failed }}
        </p>
      </button>

      <button
        type="button"
        class="rounded-lg border p-3.5 text-start transition-colors"
        :class="activeShortcut === 'pending'
          ? 'border-warning bg-warning/5'
          : 'border-default bg-surface hover:bg-surface-muted'"
        data-testid="counter-pending"
        @click="applyCounter('pending')"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-medium text-muted">
            {{ t('notifications.messages.counters.pendingNow') }}
          </span>
          <UIcon
            name="i-lucide-clock"
            class="h-4 w-4 text-warning"
          />
        </div>
        <p class="mt-1 text-2xl font-semibold text-default">
          {{ summary.pending }}
        </p>
      </button>

      <button
        type="button"
        class="rounded-lg border p-3.5 text-start transition-colors"
        :class="activeShortcut === 'consent'
          ? 'border-primary bg-primary/5'
          : 'border-default bg-surface hover:bg-surface-muted'"
        data-testid="counter-consent"
        @click="applyCounter('consent')"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-medium text-muted">
            {{ t('notifications.messages.counters.skippedConsent30d') }}
          </span>
          <UIcon
            name="i-lucide-shield-off"
            class="h-4 w-4 text-muted"
          />
        </div>
        <p class="mt-1 text-2xl font-semibold text-default">
          {{ summary.skipped_consent }}
        </p>
      </button>
    </div>

    <!-- Shortcuts + filter controls -->
    <UCard>
      <div class="space-y-3">
        <div class="flex flex-wrap items-center gap-2">
          <UButton
            size="xs"
            :color="activeShortcut === 'all' ? 'primary' : 'neutral'"
            :variant="activeShortcut === 'all' ? 'soft' : 'outline'"
            :label="t('notifications.messages.shortcuts.all')"
            @click="applyShortcut('all')"
          />
          <UButton
            size="xs"
            :color="activeShortcut === 'failed' ? 'error' : 'neutral'"
            :variant="activeShortcut === 'failed' ? 'soft' : 'outline'"
            :label="t('notifications.messages.shortcuts.failed')"
            data-testid="shortcut-failed"
            @click="applyShortcut('failed')"
          />
          <UButton
            size="xs"
            :color="activeShortcut === 'pending' ? 'warning' : 'neutral'"
            :variant="activeShortcut === 'pending' ? 'soft' : 'outline'"
            :label="t('notifications.messages.shortcuts.pending')"
            data-testid="shortcut-pending"
            @click="applyShortcut('pending')"
          />
          <UButton
            size="xs"
            :color="activeShortcut === 'consent' ? 'primary' : 'neutral'"
            :variant="activeShortcut === 'consent' ? 'soft' : 'outline'"
            :label="t('notifications.messages.shortcuts.skippedConsent')"
            data-testid="shortcut-consent"
            @click="applyShortcut('consent')"
          />

          <UButton
            v-if="hasActiveFilters"
            size="xs"
            color="neutral"
            variant="ghost"
            icon="i-lucide-x"
            class="ms-auto"
            :label="t('notifications.messages.filters.clear')"
            @click="clearFilters"
          />
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-2.5">
          <UInput
            v-if="!isPatientScoped"
            v-model="patientSearch"
            icon="i-lucide-search"
            :placeholder="t('notifications.messages.filters.searchPatient')"
            size="sm"
            data-testid="filter-patient-search"
          />

          <USelect
            v-model="channel"
            :items="channelOptions"
            value-key="value"
            size="sm"
            :aria-label="t('notifications.messages.filters.channel')"
          />

          <USelect
            v-model="statusFilter"
            :items="statusOptions"
            value-key="value"
            size="sm"
            :aria-label="t('notifications.messages.filters.status')"
          />

          <USelect
            v-model="templateKey"
            :items="templateOptions"
            value-key="value"
            size="sm"
            :aria-label="t('notifications.messages.filters.template')"
          />

          <USelect
            v-if="isPatientScoped"
            v-model="direction"
            :items="directionOptions"
            value-key="value"
            size="sm"
            :aria-label="t('notifications.messages.filters.direction')"
          />

          <UInput
            v-model="dateFrom"
            type="date"
            size="sm"
            :aria-label="t('notifications.messages.filters.dateFrom')"
          />

          <UInput
            v-model="dateTo"
            type="date"
            size="sm"
            :aria-label="t('notifications.messages.filters.dateTo')"
          />
        </div>
      </div>
    </UCard>

    <!-- Table -->
    <UCard>
      <USkeleton
        v-if="loading"
        class="h-48 w-full"
      />

      <div
        v-else-if="loadError"
        class="py-8 text-center space-y-3"
        role="alert"
      >
        <p class="text-sm text-error">
          {{ t('notifications.messages.loadError') }}
        </p>
        <UButton
          size="sm"
          color="neutral"
          variant="outline"
          :label="t('notifications.messages.actions.reload')"
          @click="loadData()"
        />
      </div>

      <div
        v-else-if="items.length === 0"
        class="py-10 text-center text-sm text-muted"
      >
        {{ t('notifications.messages.empty') }}
      </div>

      <div
        v-else
        class="overflow-x-auto"
      >
        <table class="w-full text-xs sm:text-sm">
          <thead>
            <tr class="border-b border-default text-xs text-muted">
              <th class="py-2 pe-2 text-start font-medium">
                {{ t('notifications.messages.columns.date') }}
              </th>
              <th class="px-1.5 py-2 text-center font-medium">
                {{ t('notifications.messages.columns.channel') }}
              </th>
              <th
                v-if="!isPatientScoped"
                class="px-2 py-2 text-start font-medium"
              >
                {{ t('notifications.messages.columns.patient') }}
              </th>
              <th class="px-2 py-2 text-start font-medium">
                {{ t('notifications.messages.columns.recipient') }}
              </th>
              <th class="px-2 py-2 text-start font-medium">
                {{ t('notifications.messages.columns.template') }}
              </th>
              <th class="px-2 py-2 text-start font-medium">
                {{ t('notifications.messages.columns.status') }}
              </th>
              <th class="px-1.5 py-2 text-center font-medium">
                {{ t('notifications.messages.columns.attempts') }}
              </th>
              <th class="px-2 py-2 text-start font-medium">
                {{ t('notifications.messages.columns.origin') }}
              </th>
              <th class="ps-2 py-2 text-end font-medium">
                {{ t('notifications.messages.columns.actions') }}
              </th>
            </tr>
          </thead>
          <tbody class="divide-y divide-default">
            <tr
              v-for="item in items"
              :key="item.id"
              class="hover:bg-surface-muted/60 transition-colors cursor-pointer"
              @click="selectedMessageId = item.id"
            >
              <td class="py-2 pe-2 whitespace-nowrap text-xs text-muted">
                {{ formatDate(item.created_at) }}
              </td>
              <td class="px-1.5 py-2 text-center">
                <span
                  class="inline-flex items-center justify-center"
                  :title="channelLabel(item.channel)"
                >
                  <UIcon
                    :name="channelIcon(item.channel)"
                    class="h-4 w-4 text-default"
                    :aria-label="channelLabel(item.channel)"
                  />
                </span>
              </td>
              <td
                v-if="!isPatientScoped"
                class="px-2 py-2 whitespace-nowrap"
                @click.stop
              >
                <NuxtLink
                  v-if="item.patient_id && item.patient_name"
                  :to="`/patients/${item.patient_id}`"
                  class="text-primary hover:underline font-medium"
                >
                  {{ item.patient_name }}
                </NuxtLink>
                <span
                  v-else
                  class="text-muted"
                >
                  —
                </span>
              </td>
              <td
                class="px-2 py-2 max-w-[10rem] truncate text-xs text-default"
                :title="item.to_address || undefined"
              >
                {{ item.to_address || '—' }}
              </td>
              <td class="px-2 py-2 max-w-[11rem]">
                <div class="truncate font-medium text-default">
                  {{ formatTemplateLabel(item.template_key, t, te) }}
                </div>
                <div
                  v-if="item.subject"
                  class="truncate text-xs text-muted"
                >
                  {{ item.subject }}
                </div>
              </td>
              <td class="px-2 py-2">
                <div class="flex flex-col gap-0.5">
                  <div>
                    <UBadge
                      :color="statusBadgeColor(item.status)"
                      variant="soft"
                      size="sm"
                    >
                      {{ statusLabel(item.status) }}
                    </UBadge>
                  </div>
                  <span
                    v-if="item.status === 'skipped' && item.status_reason"
                    class="text-xs text-muted max-w-[11rem] truncate"
                    :title="formatSkipReason(item.status_reason, t, te)"
                  >
                    {{ formatSkipReason(item.status_reason, t, te) }}
                  </span>
                </div>
              </td>
              <td class="px-1.5 py-2 text-center whitespace-nowrap text-xs text-muted">
                <template v-if="item.direction === 'outbound'">
                  {{ item.attempts }}/{{ item.max_attempts }}
                </template>
                <template v-else>
                  —
                </template>
              </td>
              <td
                class="px-2 py-2 max-w-[8.5rem] truncate text-xs text-muted"
                :title="formatOriginLabel(item.triggered_by_event, item.direction, t, te)"
              >
                {{ formatOriginLabel(item.triggered_by_event, item.direction, t, te) }}
              </td>
              <td
                class="ps-2 py-2 text-end whitespace-nowrap"
                @click.stop
              >
                <div class="inline-flex items-center justify-end gap-1">
                  <UButton
                    v-if="canRetryRow(item)"
                    size="xs"
                    color="primary"
                    variant="soft"
                    icon="i-lucide-rotate-cw"
                    :loading="actingId === item.id"
                    :label="t('notifications.messages.actions.retry')"
                    data-testid="row-retry-button"
                    @click="handleRetry(item)"
                  />
                  <UButton
                    v-if="canCancelRow(item)"
                    size="xs"
                    color="error"
                    variant="soft"
                    icon="i-lucide-x-circle"
                    :loading="actingId === item.id"
                    :label="t('notifications.messages.actions.cancel')"
                    data-testid="row-cancel-button"
                    @click="handleCancel(item)"
                  />
                  <UButton
                    size="xs"
                    color="neutral"
                    variant="ghost"
                    icon="i-lucide-eye"
                    :aria-label="t('notifications.messages.actions.viewDetail')"
                    @click="selectedMessageId = item.id"
                  />
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Pagination -->
      <div
        v-if="!loading && total > 0"
        class="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-default pt-3 text-xs text-muted"
      >
        <span>
          {{ t('notifications.messages.pagination.summary', { count: total, page, totalPages }) }}
        </span>
        <div class="flex items-center gap-2">
          <UButton
            size="xs"
            color="neutral"
            variant="outline"
            icon="i-lucide-chevron-left"
            :disabled="page <= 1"
            :label="t('notifications.messages.pagination.previous')"
            @click="page--"
          />
          <UButton
            size="xs"
            color="neutral"
            variant="outline"
            trailing-icon="i-lucide-chevron-right"
            :disabled="page >= totalPages"
            :label="t('notifications.messages.pagination.next')"
            @click="page++"
          />
        </div>
      </div>
    </UCard>

    <!-- Duplicate-delivery confirmation before retrying an ambiguous message -->
    <UModal
      :open="pendingRetryConfirm !== null"
      :title="t('notifications.messages.actions.retryDuplicateTitle')"
      :description="t('notifications.messages.actions.retryDuplicateDescription')"
      data-testid="retry-duplicate-confirm-modal"
      @update:open="(v: boolean) => { if (!v) pendingRetryConfirm = null }"
    >
      <template #footer>
        <div class="flex w-full justify-end gap-2">
          <UButton
            color="neutral"
            variant="outline"
            :label="t('notifications.messages.actions.cancel')"
            data-testid="retry-duplicate-cancel"
            @click="pendingRetryConfirm = null"
          />
          <UButton
            color="warning"
            variant="solid"
            icon="i-lucide-rotate-cw"
            :label="t('notifications.messages.actions.retryDuplicateConfirm')"
            data-testid="retry-duplicate-confirm"
            @click="confirmDuplicateRetry"
          />
        </div>
      </template>
    </UModal>

    <!-- Shared detail slideover (#1611) -->
    <CommunicationMessageDetail
      v-if="selectedMessageId"
      :ctx="{
        sourceTable: 'communication_messages',
        sourceId: selectedMessageId,
        close: () => { selectedMessageId = null },
        onChanged: () => { void loadData(false) }
      }"
    />
  </div>
</template>
