import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { hasAnyPendingSource, usePendingCounters } from '~/composables/usePendingCounters'
import {
  clearPendingCounters,
  listPendingCounters,
  registerPendingCounter,
  unregisterPendingCounter,
  type PendingCounterSpec
} from '~/composables/usePendingRegistry'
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

// The host knows no module: it only sees whatever modules registered.
function fake(id: string, module: string, permission: string, order: number, shape: 'paginated' | 'count' = 'paginated'): PendingCounterSpec {
  return {
    id,
    module,
    permission: permission as PendingCounterSpec['permission'],
    labelKey: `fake.${id}`,
    icon: 'i-lucide-circle',
    tone: 'default',
    order,
    buildQuery: () => ({
      to: `/${id}?status=x`,
      apiUrls: [`/api/${id}?status=x&page_size=1`],
      responseShape: shape
    })
  }
}

const A = fake('alpha', 'mod_a', 'alpha.read', 10)
const B = fake('beta', 'mod_b', 'beta.read', 20)
const C = fake('gamma', 'mod_c', 'gamma.read', 30, 'count')
const COUNTS: Record<string, number> = { alpha: 4, beta: 2, gamma: 7 }

function mockEndpoints(overrides: Record<string, () => Promise<unknown>> = {}) {
  apiGet.mockImplementation((url: string) => {
    const id = url.replace(/^\/api\//, '').split('?')[0]!
    if (overrides[id]) return overrides[id]()
    if (!(id in COUNTS)) return Promise.reject(new Error(`Unexpected URL: ${url}`))
    return Promise.resolve(id === 'gamma' ? { data: COUNTS[id] } : { data: [], total: COUNTS[id], page: 1, page_size: 1 })
  })
}

beforeEach(() => {
  apiGet.mockReset()
  grantedPermissions.current = new Set(['alpha.read', 'beta.read', 'gamma.read'])
  activeModules.current = ref<ActiveModule[] | null>(makeActiveModules(['mod_a', 'mod_b', 'mod_c']))
  clearPendingCounters()
  registerPendingCounter(C)
  registerPendingCounter(A)
  registerPendingCounter(B)
  clearSlots()
})

describe('pending counter registry', () => {
  it('lists registered counters by order, and replaces an entry registered twice', () => {
    expect(listPendingCounters().map(c => c.id)).toEqual(['alpha', 'beta', 'gamma'])
    registerPendingCounter({ ...A, order: 50 })
    expect(listPendingCounters().map(c => c.id)).toEqual(['beta', 'gamma', 'alpha'])
    unregisterPendingCounter('beta')
    expect(listPendingCounters().map(c => c.id)).toEqual(['gamma', 'alpha'])
  })
})

describe('usePendingCounters', () => {
  it('renders each registered counter with its own link and count, in order', async () => {
    mockEndpoints()
    const { counters, refresh } = usePendingCounters()
    await refresh()
    expect(counters.value.map(c => [c.id, c.count, c.to])).toEqual([
      ['alpha', 4, '/alpha?status=x'],
      ['beta', 2, '/beta?status=x'],
      ['gamma', 7, '/gamma?status=x']
    ])
    for (const call of apiGet.mock.calls) {
      expect(call[1]).toEqual({ errorToast: false })
    }
  })

  it('omits and never fetches a counter without its permission', async () => {
    grantedPermissions.current = new Set(['alpha.read', 'gamma.read'])
    mockEndpoints()
    const { counters, refresh } = usePendingCounters()
    await refresh()
    expect(counters.value.map(c => c.id)).toEqual(['alpha', 'gamma'])
    expect(apiGet.mock.calls.some(c => String(c[0]).startsWith('/api/beta'))).toBe(false)
  })

  it('omits a counter whose module is not installed', async () => {
    activeModules.current!.value = makeActiveModules(['mod_a', 'mod_c'])
    mockEndpoints()
    const { counters, refresh } = usePendingCounters()
    await refresh()
    expect(counters.value.map(c => c.id)).toEqual(['alpha', 'gamma'])
  })

  it('a module that never registered simply has no counter', async () => {
    unregisterPendingCounter('beta')
    mockEndpoints()
    const { counters, refresh } = usePendingCounters()
    await refresh()
    expect(counters.value.map(c => c.id)).toEqual(['alpha', 'gamma'])
  })

  it('a failing counter is reported and hides only that counter', async () => {
    mockEndpoints({ beta: () => Promise.reject(Object.assign(new Error('Not Found'), { statusCode: 404 })) })
    const { counters, failedCount, hasErrors, refresh } = usePendingCounters()
    await refresh()
    expect(counters.value.map(c => c.id)).toEqual(['alpha', 'gamma'])
    expect(failedCount.value).toBe(1)
    expect(hasErrors.value).toBe(true)
  })

  it('sets allZero when every visible counter is 0 and none failed', async () => {
    mockEndpoints({
      alpha: () => Promise.resolve({ data: [], total: 0, page: 1, page_size: 1 }),
      beta: () => Promise.resolve({ data: [], total: 0, page: 1, page_size: 1 }),
      gamma: () => Promise.resolve({ data: 0 })
    })
    const { counters, allZero, hasErrors, refresh } = usePendingCounters()
    await refresh()
    expect(counters.value).toHaveLength(3)
    expect(allZero.value).toBe(true)
    expect(hasErrors.value).toBe(false)
  })

  it('keeps allZero false and sets hasErrors when one counter fails and the rest are 0', async () => {
    mockEndpoints({
      alpha: () => Promise.resolve({ data: [], total: 0, page: 1, page_size: 1 }),
      beta: () => Promise.reject(Object.assign(new Error('Server Error'), { statusCode: 500 })),
      gamma: () => Promise.resolve({ data: 0 })
    })
    const { counters, allZero, hasErrors, refresh } = usePendingCounters()
    await refresh()
    expect(counters.value).toHaveLength(2)
    expect(allZero.value).toBe(false)
    expect(hasErrors.value).toBe(true)
  })

  it('refetches fresh values on subsequent calls without stale caching (#1561)', async () => {
    let alpha = 2
    mockEndpoints({ alpha: () => Promise.resolve({ data: [], total: alpha, page: 1, page_size: 1 }) })
    const first = usePendingCounters()
    await first.refresh()
    expect(first.counters.value[0]?.count).toBe(2)
    alpha = 9
    const second = usePendingCounters()
    await second.refresh()
    expect(second.counters.value[0]?.count).toBe(9)
  })

  it('gates the dashboard.attention slot on having at least one permitted active counter', async () => {
    await registerPendingSlot(useNuxtApp())
    expect(hasAnyPendingSource(p => grantedPermissions.current.has(p), activeModules.current!.value)).toBe(true)
    const withAccess = resolveSlot('dashboard.attention', {}, { can: () => true })
    expect(withAccess.find(e => e.id === 'host.dashboard.pending')?.labelKey).toBe('dashboard.pending.title')

    grantedPermissions.current = new Set()
    expect(resolveSlot('dashboard.attention', {}, { can: () => true })).toEqual([])

    grantedPermissions.current = new Set(['alpha.read'])
    activeModules.current!.value = []
    expect(resolveSlot('dashboard.attention', {}, { can: () => true })).toEqual([])
  })
})
