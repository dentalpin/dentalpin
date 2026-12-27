import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { PERMISSIONS } from '~/config/permissions'
import {
  PENDING_SOURCES,
  failedMessagesDateFrom,
  hasAnyPendingSource,
  usePendingCounters,
  type PendingSourceId
} from '~/composables/usePendingCounters'
import { clearSlots, resolveSlot } from '~/composables/useModuleSlots'
import registerPendingSlot from '~/plugins/pending.slots.client'
import type { ActiveModule } from '~/types'

const { apiGet, grantedPermissions, activeModules, currentClinic } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  grantedPermissions: { current: new Set<string>() },
  activeModules: { current: null as ReturnType<typeof ref<ActiveModule[] | null>> | null },
  currentClinic: { current: null as ReturnType<typeof ref<{ id: string, timezone?: string } | null>> | null }
}))

mockNuxtImport('useApi', () => () => ({
  get: apiGet,
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  del: vi.fn()
}))

mockNuxtImport('usePermissions', () => () => ({
  can: (permission: string) => grantedPermissions.current.has(permission)
}))

mockNuxtImport('useActiveModulesState', () => () => {
  if (!activeModules.current) {
    activeModules.current = ref<ActiveModule[] | null>([])
  }
  return activeModules.current
})

mockNuxtImport('useClinicState', () => () => {
  if (!currentClinic.current) {
    currentClinic.current = ref<{ id: string, timezone?: string } | null>({ id: 'clinic-1', timezone: 'Europe/Madrid' })
  }
  return { currentClinic: currentClinic.current }
})

function makeActiveModules(names: string[]): ActiveModule[] {
  return names.map(name => ({
    name,
    version: '1.0.0',
    category: 'official',
    summary: name,
    navigation: [],
    permissions: []
  }))
}

const ALL_MODULES = [
  'recalls',
  'budget',
  'treatment_plan',
  'online_booking',
  'notifications',
  'staff_tasks'
]

const ALL_PERMISSIONS = [
  PERMISSIONS.recalls.read,
  PERMISSIONS.budget.read,
  PERMISSIONS.treatmentPlans.read,
  PERMISSIONS.onlineBooking.read,
  PERMISSIONS.notifications.logsRead,
  PERMISSIONS.staffTasks.read
]

function expectedLinks(): Record<PendingSourceId, string> {
  const dateFrom = failedMessagesDateFrom('Europe/Madrid')
  return {
    calls: '/recalls?overdue=true&month=&status=__any__',
    budgets: '/budgets?status=sent',
    plans: '/treatment-plans?tab=sin_cita',
    onlineRequests: '/online-booking',
    failedMessages: `/messages?status=failed&date_from=${dateFrom}`,
    openTasks: '/tasks?status=open'
  }
}

const SAMPLE_COUNTS: Record<PendingSourceId, number> = {
  calls: 5, // 3 pending + 2 contacted_no_answer
  budgets: 4,
  plans: 2,
  onlineRequests: 3,
  failedMessages: 1,
  openTasks: 6
}

function mockAllEndpoints(overrides: Partial<Record<PendingSourceId, () => Promise<unknown>>> = {}) {
  apiGet.mockImplementation((url: string) => {
    if (url.startsWith('/api/v1/recalls/?status=pending&overdue=true&page_size=1')) {
      return overrides.calls
        ? overrides.calls()
        : Promise.resolve({ data: [], total: 3, page: 1, page_size: 1 })
    }
    if (url.startsWith('/api/v1/recalls/?status=contacted_no_answer&overdue=true&page_size=1')) {
      return overrides.calls
        ? overrides.calls()
        : Promise.resolve({ data: [], total: 2, page: 1, page_size: 1 })
    }
    if (url === '/api/v1/budget/budgets?status=sent&page_size=1') {
      return overrides.budgets
        ? overrides.budgets()
        : Promise.resolve({ data: [], total: 4, page: 1, page_size: 1 })
    }
    if (url === '/api/v1/treatment_plan/treatment-plans/pipeline?tab=sin_cita&page_size=1') {
      return overrides.plans
        ? overrides.plans()
        : Promise.resolve({ data: [], total: 2, page: 1, page_size: 1 })
    }
    if (url === '/api/v1/online_booking/requests/count') {
      return overrides.onlineRequests
        ? overrides.onlineRequests()
        : Promise.resolve({ data: 3 })
    }
    if (url.startsWith('/api/v1/notifications/logs?status=failed&date_from=')) {
      return overrides.failedMessages
        ? overrides.failedMessages()
        : Promise.resolve({ data: [], total: 1, page: 1, page_size: 1 })
    }
    if (url === '/api/v1/staff_tasks/?task_status=open&page_size=1') {
      return overrides.openTasks
        ? overrides.openTasks()
        : Promise.resolve({ data: [], total: 6, page: 1, page_size: 1 })
    }
    return Promise.reject(new Error(`Unexpected URL: ${url}`))
  })
}

beforeEach(() => {
  apiGet.mockReset()
  grantedPermissions.current = new Set(ALL_PERMISSIONS)
  activeModules.current = ref<ActiveModule[] | null>(makeActiveModules(ALL_MODULES))
  clearSlots()
})

describe('usePendingCounters', () => {
  it('exposes the six sources with exact target routes', () => {
    const links = expectedLinks()
    expect(PENDING_SOURCES.map(s => s.id)).toEqual([
      'calls',
      'budgets',
      'plans',
      'onlineRequests',
      'failedMessages',
      'openTasks'
    ])
    for (const src of PENDING_SOURCES) {
      expect(src.buildQuery({ timeZone: 'Europe/Madrid' }).to).toBe(links[src.id])
    }
  })

  it.each(PENDING_SOURCES)('source "$id": renders count with permission and installed module', async (src) => {
    const links = expectedLinks()
    grantedPermissions.current = new Set([src.permission])
    activeModules.current!.value = makeActiveModules([src.module])
    mockAllEndpoints()

    const { counters, refresh } = usePendingCounters()
    await refresh()

    expect(counters.value).toHaveLength(1)
    expect(counters.value[0]?.id).toBe(src.id)
    expect(counters.value[0]?.count).toBe(SAMPLE_COUNTS[src.id])
    expect(counters.value[0]?.to).toBe(links[src.id])
    for (const call of apiGet.mock.calls) {
      expect(call[1]).toEqual({ errorToast: false })
    }
  })

  it.each(PENDING_SOURCES)('source "$id": omitted and never fetched without permission', async (src) => {
    grantedPermissions.current = new Set(ALL_PERMISSIONS.filter(p => p !== src.permission))
    mockAllEndpoints()

    const { counters, refresh } = usePendingCounters()
    await refresh()

    expect(counters.value.map(c => c.id)).not.toContain(src.id)
    expect(counters.value).toHaveLength(5)
  })

  it.each(PENDING_SOURCES)('source "$id": omitted when its module is not installed', async (src) => {
    activeModules.current!.value = makeActiveModules(ALL_MODULES.filter(m => m !== src.module))
    mockAllEndpoints()

    const { counters, refresh } = usePendingCounters()
    await refresh()

    expect(counters.value.map(c => c.id)).not.toContain(src.id)
    expect(counters.value).toHaveLength(5)
  })

  it.each(PENDING_SOURCES)('source "$id": 404 hides only that counter while the other five still load', async (src) => {
    const err404 = Object.assign(new Error('Not Found'), { statusCode: 404 })
    mockAllEndpoints({ [src.id]: () => Promise.reject(err404) })

    const { counters, refresh } = usePendingCounters()
    await refresh()

    expect(counters.value.map(c => c.id)).not.toContain(src.id)
    expect(counters.value).toHaveLength(5)
    for (const item of counters.value) {
      expect(item.count).toBe(SAMPLE_COUNTS[item.id])
    }
  })

  it('sets allZero when every visible counter is 0 and none failed', async () => {
    mockAllEndpoints({
      calls: () => Promise.resolve({ data: [], total: 0, page: 1, page_size: 1 }),
      budgets: () => Promise.resolve({ data: [], total: 0, page: 1, page_size: 1 }),
      plans: () => Promise.resolve({ data: [], total: 0, page: 1, page_size: 1 }),
      onlineRequests: () => Promise.resolve({ data: 0 }),
      failedMessages: () => Promise.resolve({ data: [], total: 0, page: 1, page_size: 1 }),
      openTasks: () => Promise.resolve({ data: [], total: 0, page: 1, page_size: 1 })
    })

    const { counters, allZero, hasErrors, refresh } = usePendingCounters()
    await refresh()

    expect(counters.value).toHaveLength(6)
    expect(allZero.value).toBe(true)
    expect(hasErrors.value).toBe(false)
  })

  it('keeps allZero false and sets hasErrors when one source fails and the rest are 0', async () => {
    mockAllEndpoints({
      calls: () => Promise.resolve({ data: [], total: 0, page: 1, page_size: 1 }),
      budgets: () => Promise.resolve({ data: [], total: 0, page: 1, page_size: 1 }),
      plans: () => Promise.resolve({ data: [], total: 0, page: 1, page_size: 1 }),
      onlineRequests: () => Promise.resolve({ data: 0 }),
      failedMessages: () => Promise.reject(Object.assign(new Error('Server Error'), { statusCode: 500 })),
      openTasks: () => Promise.resolve({ data: [], total: 0, page: 1, page_size: 1 })
    })

    const { counters, allZero, hasErrors, failedCount, refresh } = usePendingCounters()
    await refresh()

    expect(counters.value).toHaveLength(5)
    expect(failedCount.value).toBe(1)
    expect(allZero.value).toBe(false)
    expect(hasErrors.value).toBe(true)
  })

  it('refetches fresh values on subsequent calls without stale caching (#1561)', async () => {
    let taskCount = 2
    grantedPermissions.current = new Set([PERMISSIONS.staffTasks.read])
    activeModules.current!.value = makeActiveModules(['staff_tasks'])
    mockAllEndpoints({
      openTasks: () => Promise.resolve({ data: [], total: taskCount, page: 1, page_size: 1 })
    })

    const first = usePendingCounters()
    await first.refresh()
    expect(first.counters.value[0]?.count).toBe(2)

    taskCount = 7
    const second = usePendingCounters()
    await second.refresh()
    expect(second.counters.value[0]?.count).toBe(7)
  })

  it('gates the dashboard.attention slot on having at least one permitted active source', async () => {
    await registerPendingSlot(useNuxtApp())

    expect(hasAnyPendingSource(p => grantedPermissions.current.has(p), activeModules.current!.value)).toBe(true)
    const withAccess = resolveSlot('dashboard.attention', {}, { can: () => true })
    expect(withAccess.map(e => e.id)).toContain('host.dashboard.pending')
    expect(withAccess.find(e => e.id === 'host.dashboard.pending')?.labelKey).toBe('dashboard.pending.title')

    grantedPermissions.current = new Set()
    expect(resolveSlot('dashboard.attention', {}, { can: () => true })).toEqual([])

    grantedPermissions.current = new Set(ALL_PERMISSIONS)
    activeModules.current!.value = []
    expect(resolveSlot('dashboard.attention', {}, { can: () => true })).toEqual([])
  })
})
