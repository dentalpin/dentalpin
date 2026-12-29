import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import PendingCard from '~/components/home/PendingCard.vue'
import {
  clearPendingCounters,
  registerPendingCounter,
  type PendingCounterSpec
} from '~/composables/usePendingRegistry'
import type { ActiveModule } from '~/types'

const { apiGet, grantedPermissions, activeModules, currentClinic } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  grantedPermissions: { current: new Set<string>() },
  activeModules: { current: null as ReturnType<typeof ref<ActiveModule[] | null>> | null },
  currentClinic: { current: null as ReturnType<typeof ref<{ id: string } | null>> | null }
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
    currentClinic.current = ref<{ id: string } | null>({ id: 'clinic-1' })
  }
  return { currentClinic: currentClinic.current }
})

mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('es')
}))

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

const IDS = ['calls', 'budgets', 'plans', 'onlineRequests', 'failedMessages', 'openTasks']
const ALL_MODULES = IDS.map(id => `mod_${id}`)
const ALL_PERMISSIONS = IDS.map(id => `${id}.read`)

function fakeCounter(id: string, order: number): PendingCounterSpec {
  return {
    id,
    module: `mod_${id}`,
    permission: `${id}.read` as PendingCounterSpec['permission'],
    labelKey: `fake.${id}`,
    icon: 'i-lucide-circle',
    tone: id === 'failedMessages' ? 'danger' : 'default',
    order,
    buildQuery: () => ({ to: `/${id}?x=1`, apiUrls: [`/api/${id}?page_size=1`], responseShape: 'paginated' })
  }
}

function mockCounts(counts: Record<string, number> = {}, failId?: string) {
  apiGet.mockImplementation((url: string) => {
    const id = url.replace(/^\/api\//, '').split('?')[0]!
    if (failId && id === failId) {
      return Promise.reject(Object.assign(new Error('Not Found'), { statusCode: 404 }))
    }
    return Promise.resolve({ data: [], total: counts[id] ?? 1, page: 1, page_size: 1 })
  })
}

beforeEach(() => {
  apiGet.mockReset()
  clearPendingCounters()
  IDS.forEach((id, i) => registerPendingCounter(fakeCounter(id, i)))
  grantedPermissions.current = new Set(ALL_PERMISSIONS)
  activeModules.current = ref<ActiveModule[] | null>(makeActiveModules(ALL_MODULES))
  currentClinic.current = ref<{ id: string } | null>({ id: 'clinic-1' })
})

describe('PendingCard', () => {
  it('renders all six counters with their links and numbers', async () => {
    mockCounts()
    const wrapper = await mountSuspended(PendingCard)
    await flushPromises()
    try {
      const expected: Array<[string, string, string]> = IDS.map(id => [id, '1', `/${id}?x=1`])
      for (const [id, count, href] of expected) {
        const tile = wrapper.find(`[data-testid="pending-counter-${id}"]`)
        expect(tile.exists()).toBe(true)
        expect(tile.text()).toContain(count)
        expect(tile.attributes('href')).toBe(href)
        expect(tile.attributes('data-zero')).toBe('false')
      }
      expect(wrapper.find('[data-testid="pending-all-caught-up"]').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })

  it('shows the "All caught up" state and dims zero tiles when every counter is 0', async () => {
    mockCounts(Object.fromEntries(IDS.map(id => [id, 0])))
    const wrapper = await mountSuspended(PendingCard)
    await flushPromises()
    try {
      const banner = wrapper.find('[data-testid="pending-all-caught-up"]')
      expect(banner.exists()).toBe(true)
      expect(banner.text()).toContain('dashboard.pending.allCaughtUp')
      for (const id of ['calls', 'budgets', 'plans', 'onlineRequests', 'failedMessages', 'openTasks']) {
        const tile = wrapper.find(`[data-testid="pending-counter-${id}"]`)
        expect(tile.exists()).toBe(true)
        expect(tile.attributes('data-zero')).toBe('true')
      }
    } finally {
      wrapper.unmount()
    }
  })

  it('hides a failing source (404) while keeping the remaining counters visible', async () => {
    mockCounts({}, 'failedMessages')
    const wrapper = await mountSuspended(PendingCard)
    await flushPromises()
    try {
      expect(wrapper.find('[data-testid="pending-counter-failedMessages"]').exists()).toBe(false)
      expect(wrapper.find('[data-testid="pending-counter-calls"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="pending-counter-budgets"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="pending-counter-plans"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="pending-counter-onlineRequests"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="pending-counter-openTasks"]').exists()).toBe(true)
    } finally {
      wrapper.unmount()
    }
  })

  it('does not show "All caught up" when remaining counters are 0 but one source fails, showing a subtle notice instead', async () => {
    mockCounts(Object.fromEntries(IDS.map(id => [id, 0])), 'failedMessages')
    const wrapper = await mountSuspended(PendingCard)
    await flushPromises()
    try {
      expect(wrapper.find('[data-testid="pending-all-caught-up"]').exists()).toBe(false)
      const notice = wrapper.find('[data-testid="pending-partial-error"]')
      expect(notice.exists()).toBe(true)
      expect(notice.text()).toContain('dashboard.pending.partialError')
    } finally {
      wrapper.unmount()
    }
  })

  it('renders nothing when the user has no permitted sources', async () => {
    grantedPermissions.current = new Set()
    mockCounts()
    const wrapper = await mountSuspended(PendingCard)
    await flushPromises()
    try {
      expect(wrapper.html()).toBe('<!--v-if-->')
      expect(apiGet).not.toHaveBeenCalled()
    } finally {
      wrapper.unmount()
    }
  })
})
