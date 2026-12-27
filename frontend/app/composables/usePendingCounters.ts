import { PERMISSIONS, type PermissionValue } from '~/config/permissions'
import type { ActiveModule, ApiResponse, PaginatedResponse } from '~/types'

export type PendingSourceId
  = | 'calls'
    | 'budgets'
    | 'plans'
    | 'onlineRequests'
    | 'failedMessages'
    | 'openTasks'

export type PendingCounterTone = 'default' | 'warning' | 'danger'

export interface PendingSourceSpec {
  id: PendingSourceId
  module: string
  permission: PermissionValue
  labelKey: string
  icon: string
  to: string
  tone: PendingCounterTone
}

export interface PendingCounterItem extends PendingSourceSpec {
  count: number
}

export const PENDING_SOURCES: readonly PendingSourceSpec[] = [
  {
    id: 'calls',
    module: 'recalls',
    permission: PERMISSIONS.recalls.read,
    labelKey: 'dashboard.pending.sources.calls',
    icon: 'i-lucide-phone-call',
    to: '/recalls?overdue=true&month=&status=__any__',
    tone: 'default'
  },
  {
    id: 'budgets',
    module: 'budget',
    permission: PERMISSIONS.budget.read,
    labelKey: 'dashboard.pending.sources.budgets',
    icon: 'i-lucide-file-clock',
    to: '/budgets?status=sent',
    tone: 'warning'
  },
  {
    id: 'plans',
    module: 'treatment_plan',
    permission: PERMISSIONS.treatmentPlans.read,
    labelKey: 'dashboard.pending.sources.plans',
    icon: 'i-lucide-clipboard-list',
    to: '/treatment-plans?tab=sin_cita',
    tone: 'default'
  },
  {
    id: 'onlineRequests',
    module: 'online_booking',
    permission: PERMISSIONS.onlineBooking.read,
    labelKey: 'dashboard.pending.sources.onlineRequests',
    icon: 'i-lucide-calendar-clock',
    to: '/online-booking',
    tone: 'warning'
  },
  {
    id: 'failedMessages',
    module: 'notifications',
    permission: PERMISSIONS.notifications.logsRead,
    labelKey: 'dashboard.pending.sources.failedMessages',
    icon: 'i-lucide-mail-warning',
    to: '/messages?status=failed',
    tone: 'danger'
  },
  {
    id: 'openTasks',
    module: 'staff_tasks',
    permission: PERMISSIONS.staffTasks.read,
    labelKey: 'dashboard.pending.sources.openTasks',
    icon: 'i-lucide-check-square',
    to: '/tasks',
    tone: 'default'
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

// Temporary calculation using existing recall list endpoints.
// Once EI (fix/recalls-call-list, "Por llamar" view) is merged, replace
// these two requests with the dedicated "to call" view query.
async function fetchCallsToMake(api: ReturnType<typeof useApi>): Promise<number> {
  const [pending, noAnswer] = await Promise.all([
    api.get<PaginatedResponse<unknown>>(
      '/api/v1/recalls/?status=pending&overdue=true&page_size=1',
      { errorToast: false }
    ),
    api.get<PaginatedResponse<unknown>>(
      '/api/v1/recalls/?status=contacted_no_answer&overdue=true&page_size=1',
      { errorToast: false }
    )
  ])
  return toCount(pending.total) + toCount(noAnswer.total)
}

async function fetchUnansweredBudgets(api: ReturnType<typeof useApi>): Promise<number> {
  const res = await api.get<PaginatedResponse<unknown>>(
    '/api/v1/budget/budgets?status=sent&page_size=1',
    { errorToast: false }
  )
  return toCount(res.total)
}

async function fetchPlansWithoutAppointment(api: ReturnType<typeof useApi>): Promise<number> {
  const res = await api.get<PaginatedResponse<unknown>>(
    '/api/v1/treatment_plan/treatment-plans/pipeline?tab=sin_cita&page_size=1',
    { errorToast: false }
  )
  return toCount(res.total)
}

async function fetchOnlineRequests(api: ReturnType<typeof useApi>): Promise<number> {
  // Reuses the same endpoint and count as the sidebar badge.
  const res = await api.get<ApiResponse<number>>(
    '/api/v1/online_booking/requests/count',
    { errorToast: false }
  )
  return toCount(res.data)
}

async function fetchFailedMessages(api: ReturnType<typeof useApi>): Promise<number> {
  // Reuses the same 7-day failed-count calculation as the sidebar badge.
  const res = await api.get<ApiResponse<number>>(
    '/api/v1/notifications/logs/failed-count?days=7',
    { errorToast: false }
  )
  return toCount(res.data)
}

async function fetchOpenTasks(api: ReturnType<typeof useApi>): Promise<number> {
  const res = await api.get<PaginatedResponse<unknown>>(
    '/api/v1/staff_tasks/?task_status=open&page_size=1',
    { errorToast: false }
  )
  return toCount(res.total)
}

const FETCHERS: Record<PendingSourceId, (api: ReturnType<typeof useApi>) => Promise<number>> = {
  calls: fetchCallsToMake,
  budgets: fetchUnansweredBudgets,
  plans: fetchPlansWithoutAppointment,
  onlineRequests: fetchOnlineRequests,
  failedMessages: fetchFailedMessages,
  openTasks: fetchOpenTasks
}

export function usePendingCounters() {
  const api = useApi()
  const { can } = usePermissions()
  const active = useActiveModulesState()

  // Local state per mount so returning to Home always fetches fresh counts (#1561).
  const counters = ref<PendingCounterItem[]>([])
  const loading = ref(false)
  const loaded = ref(false)
  let revision = 0

  const eligibleSources = computed<PendingSourceSpec[]>(() => {
    const activeList = active.value
    if (!activeList?.length) return []
    const installed = new Set(activeList.map(m => m.name))
    return PENDING_SOURCES.filter(src => installed.has(src.module) && can(src.permission))
  })

  const allZero = computed(() =>
    loaded.value && counters.value.length > 0 && counters.value.every(item => item.count === 0)
  )

  async function refresh(): Promise<void> {
    const request = ++revision
    const sources = eligibleSources.value
    if (!sources.length) {
      counters.value = []
      loading.value = false
      loaded.value = true
      return
    }

    loading.value = true
    try {
      const settled = await Promise.allSettled(
        sources.map(async (src) => {
          const count = await FETCHERS[src.id](api)
          return { ...src, count } satisfies PendingCounterItem
        })
      )
      if (request !== revision) return
      counters.value = settled
        .filter((res): res is PromiseFulfilledResult<PendingCounterItem> => res.status === 'fulfilled')
        .map(res => res.value)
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
    loading,
    loaded,
    allZero,
    refresh
  }
}
