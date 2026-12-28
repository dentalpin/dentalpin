import type { PermissionValue } from '~/config/permissions'
import type { ActiveModule, ApiResponse, PaginatedResponse } from '~/types'
import {
  listPendingCounters,
  type PendingCounterQuery,
  type PendingCounterSpec,
  type PendingCounterTone,
  type PendingQueryContext
} from '~/composables/usePendingRegistry'

export type { PendingCounterQuery, PendingCounterSpec, PendingCounterTone, PendingQueryContext }

export interface PendingCounterItem {
  id: string
  module: string
  permission: PermissionValue
  labelKey: string
  icon: string
  to: string
  tone: PendingCounterTone
  count: number
}

export function hasAnyPendingSource(
  can: (permission: string) => boolean,
  activeModules: ActiveModule[] | null | undefined
): boolean {
  if (!activeModules?.length) return false
  const installed = new Set(activeModules.map(m => m.name))
  return listPendingCounters().some(src => installed.has(src.module) && can(src.permission))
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
  query: PendingCounterQuery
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

  const eligibleSources = computed<PendingCounterSpec[]>(() => {
    const activeList = active.value
    if (!activeList?.length) return []
    const installed = new Set(activeList.map(m => m.name))
    return listPendingCounters().filter(src => installed.has(src.module) && can(src.permission))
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
