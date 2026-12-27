import { PERMISSIONS, type PermissionValue } from '~/config/permissions'
import type { ActiveModule, ApiResponse, PaginatedResponse } from '~/types'
import { clinicNow, toISODate } from '~/utils/wallClock'

export type PendingSourceId
  = | 'calls'
    | 'budgets'
    | 'plans'
    | 'onlineRequests'
    | 'failedMessages'
    | 'openTasks'

export type PendingCounterTone = 'default' | 'warning' | 'danger'

export interface PendingQueryContext {
  timeZone?: string | null
  now?: Date
}

export interface PendingSourceQuery {
  to: string
  apiUrls: readonly string[]
  responseShape: 'paginated' | 'count'
}

export interface PendingSourceSpec {
  id: PendingSourceId
  module: string
  permission: PermissionValue
  labelKey: string
  icon: string
  tone: PendingCounterTone
  buildQuery: (ctx?: PendingQueryContext) => PendingSourceQuery
}

export interface PendingCounterItem {
  id: PendingSourceId
  module: string
  permission: PermissionValue
  labelKey: string
  icon: string
  to: string
  tone: PendingCounterTone
  count: number
}

export const FAILED_MESSAGES_LOOKBACK_DAYS = 7

export function failedMessagesDateFrom(timeZone?: string | null, now?: Date): string {
  const base = now ? new Date(now.getTime()) : clinicNow(timeZone)
  base.setDate(base.getDate() - FAILED_MESSAGES_LOOKBACK_DAYS)
  return toISODate(base)
}

export const PENDING_SOURCES: readonly PendingSourceSpec[] = [
  {
    id: 'calls',
    module: 'recalls',
    permission: PERMISSIONS.recalls.read,
    labelKey: 'dashboard.pending.sources.calls',
    icon: 'i-lucide-phone-call',
    tone: 'default',
    buildQuery: () => {
      const overdue = 'true'
      // PR #1957 introduces status=to_call on /recalls and GET /api/v1/recalls/.
      // Until #1957 is merged into main, keep status=__any__ in the link and sum
      // pending + contacted_no_answer for the count.
      const linkParams = new URLSearchParams({
        overdue,
        month: '',
        status: '__any__'
      })
      const countStatuses = ['pending', 'contacted_no_answer'] as const
      return {
        to: `/recalls?${linkParams.toString()}`,
        apiUrls: countStatuses.map((status) => {
          const params = new URLSearchParams({
            status,
            overdue,
            page_size: '1'
          })
          return `/api/v1/recalls/?${params.toString()}`
        }),
        responseShape: 'paginated'
      }
    }
  },
  {
    id: 'budgets',
    module: 'budget',
    permission: PERMISSIONS.budget.read,
    labelKey: 'dashboard.pending.sources.budgets',
    icon: 'i-lucide-file-clock',
    tone: 'warning',
    buildQuery: () => {
      const filters = { status: 'sent' }
      return {
        to: `/budgets?${new URLSearchParams(filters).toString()}`,
        apiUrls: [
          `/api/v1/budget/budgets?${new URLSearchParams({ ...filters, page_size: '1' }).toString()}`
        ],
        responseShape: 'paginated'
      }
    }
  },
  {
    id: 'plans',
    module: 'treatment_plan',
    permission: PERMISSIONS.treatmentPlans.read,
    labelKey: 'dashboard.pending.sources.plans',
    icon: 'i-lucide-clipboard-list',
    tone: 'default',
    buildQuery: () => {
      const filters = { tab: 'sin_cita' }
      return {
        to: `/treatment-plans?${new URLSearchParams(filters).toString()}`,
        apiUrls: [
          `/api/v1/treatment_plan/treatment-plans/pipeline?${new URLSearchParams({ ...filters, page_size: '1' }).toString()}`
        ],
        responseShape: 'paginated'
      }
    }
  },
  {
    id: 'onlineRequests',
    module: 'online_booking',
    permission: PERMISSIONS.onlineBooking.read,
    labelKey: 'dashboard.pending.sources.onlineRequests',
    icon: 'i-lucide-calendar-clock',
    tone: 'warning',
    buildQuery: () => ({
      to: '/online-booking',
      apiUrls: ['/api/v1/online_booking/requests/count'],
      responseShape: 'count'
    })
  },
  {
    id: 'failedMessages',
    module: 'notifications',
    permission: PERMISSIONS.notifications.logsRead,
    labelKey: 'dashboard.pending.sources.failedMessages',
    icon: 'i-lucide-mail-warning',
    tone: 'danger',
    buildQuery: (ctx) => {
      const filters = {
        status: 'failed',
        date_from: failedMessagesDateFrom(ctx?.timeZone, ctx?.now)
      }
      return {
        to: `/messages?${new URLSearchParams(filters).toString()}`,
        apiUrls: [
          `/api/v1/notifications/logs?${new URLSearchParams({
            ...filters,
            direction: 'outbound',
            page_size: '1'
          }).toString()}`
        ],
        responseShape: 'paginated'
      }
    }
  },
  {
    id: 'openTasks',
    module: 'staff_tasks',
    permission: PERMISSIONS.staffTasks.read,
    labelKey: 'dashboard.pending.sources.openTasks',
    icon: 'i-lucide-check-square',
    tone: 'default',
    buildQuery: () => {
      const status = 'open'
      return {
        to: `/tasks?${new URLSearchParams({ status }).toString()}`,
        apiUrls: [
          `/api/v1/staff_tasks/?${new URLSearchParams({ task_status: status, page_size: '1' }).toString()}`
        ],
        responseShape: 'paginated'
      }
    }
  }
] as const

export function hasAnyPendingSource(
  can: (permission: string) => boolean,
  activeModules: ActiveModule[] | null | undefined
): boolean {
  if (!activeModules?.length) return false
  const installed = new Set(activeModules.map(m => m.name))
  return PENDING_SOURCES.some(src => installed.has(src.module) && can(src.permission))
}

function toCount(value: unknown): number {
  const n = Number(value)
  if (!Number.isFinite(n) || n < 0) {
    throw new Error('Invalid counter value')
  }
  return Math.trunc(n)
}

async function fetchSourceCount(
  api: ReturnType<typeof useApi>,
  query: PendingSourceQuery
): Promise<number> {
  if (query.responseShape === 'count') {
    const res = await api.get<ApiResponse<number>>(query.apiUrls[0]!, { errorToast: false })
    return toCount(res.data)
  }
  const responses = await Promise.all(
    query.apiUrls.map(url => api.get<PaginatedResponse<unknown>>(url, { errorToast: false }))
  )
  return responses.reduce((sum, res) => sum + toCount(res.total), 0)
}

export function usePendingCounters() {
  const api = useApi()
  const { can } = usePermissions()
  const active = useActiveModulesState()
  const { currentClinic } = useClinicState()

  // Local state per mount so returning to Home always fetches fresh counts (#1561).
  const counters = ref<PendingCounterItem[]>([])
  const failedCount = ref(0)
  const loading = ref(false)
  const loaded = ref(false)
  let revision = 0

  const eligibleSources = computed<PendingSourceSpec[]>(() => {
    const activeList = active.value
    if (!activeList?.length) return []
    const installed = new Set(activeList.map(m => m.name))
    return PENDING_SOURCES.filter(src => installed.has(src.module) && can(src.permission))
  })

  const hasErrors = computed(() => loaded.value && failedCount.value > 0)

  const allZero = computed(() =>
    loaded.value
    && failedCount.value === 0
    && counters.value.length > 0
    && counters.value.length === eligibleSources.value.length
    && counters.value.every(item => item.count === 0)
  )

  async function refresh(): Promise<void> {
    const request = ++revision
    const sources = eligibleSources.value
    if (!sources.length) {
      counters.value = []
      failedCount.value = 0
      loading.value = false
      loaded.value = true
      return
    }

    loading.value = true
    const queryCtx: PendingQueryContext = {
      timeZone: currentClinic.value?.timezone
    }
    try {
      const settled = await Promise.allSettled(
        sources.map(async (src) => {
          const query = src.buildQuery(queryCtx)
          const count = await fetchSourceCount(api, query)
          return {
            id: src.id,
            module: src.module,
            permission: src.permission,
            labelKey: src.labelKey,
            icon: src.icon,
            tone: src.tone,
            to: query.to,
            count
          } satisfies PendingCounterItem
        })
      )
      if (request !== revision) return
      counters.value = settled
        .filter((res): res is PromiseFulfilledResult<PendingCounterItem> => res.status === 'fulfilled')
        .map(res => res.value)
      failedCount.value = settled.filter(res => res.status === 'rejected').length
    } finally {
      if (request === revision) {
        loading.value = false
        loaded.value = true
      }
    }
  }

  return {
    counters,
    eligibleSources,
    failedCount,
    hasErrors,
    loading,
    loaded,
    allZero,
    refresh
  }
}
