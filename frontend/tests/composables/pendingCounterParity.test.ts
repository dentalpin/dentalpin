import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { PERMISSIONS } from '~/config/permissions'
import { usePendingCounters } from '~/composables/usePendingCounters'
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
    currentClinic.current = ref<{ id: string, timezone?: string } | null>({
      id: 'clinic-1',
      timezone: 'Europe/Madrid'
    })
  }
  return { currentClinic: currentClinic.current }
})

function makeActiveModule(name: string): ActiveModule {
  return {
    name,
    version: '1.0.0',
    category: 'official',
    summary: name,
    navigation: [],
    permissions: []
  }
}

function parseHref(href: string) {
  const url = new URL(href, 'http://localhost')
  return { path: url.pathname, params: url.searchParams }
}

beforeEach(() => {
  apiGet.mockReset()
  grantedPermissions.current = new Set()
  activeModules.current = ref<ActiveModule[] | null>([])
  currentClinic.current = ref<{ id: string, timezone?: string } | null>({
    id: 'clinic-1',
    timezone: 'Europe/Madrid'
  })
})

describe('Pending counters filter parity between count API and destination page', () => {
  it('calls: count and /recalls link share overdue=true and no month restriction', async () => {
    grantedPermissions.current = new Set([PERMISSIONS.recalls.read])
    activeModules.current!.value = [makeActiveModule('recalls')]
    apiGet.mockResolvedValue({ data: [], total: 2, page: 1, page_size: 1 })

    const { counters, refresh } = usePendingCounters()
    await refresh()

    const link = parseHref(counters.value[0]!.to)
    expect(link.path).toBe('/recalls')
    expect(link.params.get('overdue')).toBe('true')
    expect(link.params.get('month')).toBe('')
    // PR #1957 is not yet on main; link keeps __any__ until status=to_call lands.
    expect(link.params.get('status')).toBe('__any__')

    expect(apiGet).toHaveBeenCalledTimes(2)
    for (const [url] of apiGet.mock.calls as Array<[string]>) {
      const api = parseHref(url)
      expect(api.path).toBe('/api/v1/recalls/')
      expect(api.params.get('overdue')).toBe(link.params.get('overdue'))
    }
  })

  it('budgets: count and /budgets link share status=sent', async () => {
    grantedPermissions.current = new Set([PERMISSIONS.budget.read])
    activeModules.current!.value = [makeActiveModule('budget')]
    apiGet.mockResolvedValue({ data: [], total: 3, page: 1, page_size: 1 })

    const { counters, refresh } = usePendingCounters()
    await refresh()

    const link = parseHref(counters.value[0]!.to)
    const api = parseHref((apiGet.mock.calls[0] as [string])[0])
    expect(link.path).toBe('/budgets')
    expect(api.path).toBe('/api/v1/budget/budgets')
    expect(link.params.get('status')).toBe('sent')
    expect(api.params.get('status')).toBe(link.params.get('status'))
  })

  it('plans: count and /treatment-plans link share tab=sin_cita', async () => {
    grantedPermissions.current = new Set([PERMISSIONS.treatmentPlans.read])
    activeModules.current!.value = [makeActiveModule('treatment_plan')]
    apiGet.mockResolvedValue({ data: [], total: 2, page: 1, page_size: 1 })

    const { counters, refresh } = usePendingCounters()
    await refresh()

    const link = parseHref(counters.value[0]!.to)
    const api = parseHref((apiGet.mock.calls[0] as [string])[0])
    expect(link.path).toBe('/treatment-plans')
    expect(api.path).toBe('/api/v1/treatment_plan/treatment-plans/pipeline')
    expect(link.params.get('tab')).toBe('sin_cita')
    expect(api.params.get('tab')).toBe(link.params.get('tab'))
  })

  it('onlineRequests: count and /online-booking link target the default pending inbox', async () => {
    grantedPermissions.current = new Set([PERMISSIONS.onlineBooking.read])
    activeModules.current!.value = [makeActiveModule('online_booking')]
    apiGet.mockResolvedValue({ data: 4 })

    const { counters, refresh } = usePendingCounters()
    await refresh()

    const link = parseHref(counters.value[0]!.to)
    const api = parseHref((apiGet.mock.calls[0] as [string])[0])
    expect(link.path).toBe('/online-booking')
    expect(link.params.get('status')).toBeNull()
    expect(api.path).toBe('/api/v1/online_booking/requests/count')
  })

  it('failedMessages: count and /messages link share status=failed and the exact same date_from', async () => {
    grantedPermissions.current = new Set([PERMISSIONS.notifications.logsRead])
    activeModules.current!.value = [makeActiveModule('notifications')]
    apiGet.mockResolvedValue({ data: [], total: 2, page: 1, page_size: 1 })

    const { counters, refresh } = usePendingCounters()
    await refresh()

    const link = parseHref(counters.value[0]!.to)
    const api = parseHref((apiGet.mock.calls[0] as [string])[0])
    expect(link.path).toBe('/messages')
    expect(link.params.get('status')).toBe('failed')
    expect(link.params.get('date_from')).toMatch(/^\d{4}-\d{2}-\d{2}$/)

    // Count must query /api/v1/notifications/logs with the exact same filters the /messages page uses.
    expect(api.path).toBe('/api/v1/notifications/logs')
    expect(api.params.get('status')).toBe(link.params.get('status'))
    expect(api.params.get('date_from')).toBe(link.params.get('date_from'))
    expect(api.params.get('direction')).toBe('outbound')
  })

  it('openTasks: count and /tasks link share status=open', async () => {
    grantedPermissions.current = new Set([PERMISSIONS.staffTasks.read])
    activeModules.current!.value = [makeActiveModule('staff_tasks')]
    apiGet.mockResolvedValue({ data: [], total: 1, page: 1, page_size: 1 })

    const { counters, refresh } = usePendingCounters()
    await refresh()

    const link = parseHref(counters.value[0]!.to)
    const api = parseHref((apiGet.mock.calls[0] as [string])[0])
    expect(link.path).toBe('/tasks')
    expect(link.params.get('status')).toBe('open')
    expect(api.path).toBe('/api/v1/staff_tasks/')
    expect(api.params.get('task_status')).toBe(link.params.get('status'))
  })
})
