import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import PendingCard from '~/components/home/PendingCard.vue'
import { failedMessagesDateFrom } from '~/composables/usePendingCounters'
import { PERMISSIONS } from '~/config/permissions'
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

function mockCounts(counts: {
  pendingRecalls?: number
  noAnswerRecalls?: number
  budgets?: number
  plans?: number
  onlineRequests?: number
  failedMessages?: number
  openTasks?: number
  failUrl?: string
} = {}) {
  apiGet.mockImplementation((url: string) => {
    if (counts.failUrl && url.startsWith(counts.failUrl)) {
      return Promise.reject(Object.assign(new Error('Not Found'), { statusCode: 404 }))
    }
    if (url.startsWith('/api/v1/recalls/?status=pending')) {
      return Promise.resolve({ data: [], total: counts.pendingRecalls ?? 2, page: 1, page_size: 1 })
    }
    if (url.startsWith('/api/v1/recalls/?status=contacted_no_answer')) {
      return Promise.resolve({ data: [], total: counts.noAnswerRecalls ?? 1, page: 1, page_size: 1 })
    }
    if (url.startsWith('/api/v1/budget/budgets')) {
      return Promise.resolve({ data: [], total: counts.budgets ?? 4, page: 1, page_size: 1 })
    }
    if (url.startsWith('/api/v1/treatment_plan/treatment-plans/pipeline')) {
      return Promise.resolve({ data: [], total: counts.plans ?? 2, page: 1, page_size: 1 })
    }
    if (url.startsWith('/api/v1/online_booking/requests/count')) {
      return Promise.resolve({ data: counts.onlineRequests ?? 3 })
    }
    if (url.startsWith('/api/v1/notifications/logs')) {
      return Promise.resolve({ data: [], total: counts.failedMessages ?? 1, page: 1, page_size: 1 })
    }
    if (url.startsWith('/api/v1/staff_tasks/')) {
      return Promise.resolve({ data: [], total: counts.openTasks ?? 5, page: 1, page_size: 1 })
    }
    return Promise.reject(new Error(`Unexpected URL: ${url}`))
  })
}

beforeEach(() => {
  apiGet.mockReset()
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
      const dateFrom = failedMessagesDateFrom()
      const expected: Array<[string, string, string]> = [
        ['calls', '3', '/recalls?overdue=true&month=&status=__any__'],
        ['budgets', '4', '/budgets?status=sent'],
        ['plans', '2', '/treatment-plans?tab=sin_cita'],
        ['onlineRequests', '3', '/online-booking'],
        ['failedMessages', '1', `/messages?status=failed&date_from=${dateFrom}`],
        ['openTasks', '5', '/tasks?status=open']
      ]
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
    mockCounts({
      pendingRecalls: 0,
      noAnswerRecalls: 0,
      budgets: 0,
      plans: 0,
      onlineRequests: 0,
      failedMessages: 0,
      openTasks: 0
    })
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
    mockCounts({ failUrl: '/api/v1/notifications/logs' })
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
    mockCounts({
      pendingRecalls: 0,
      noAnswerRecalls: 0,
      budgets: 0,
      plans: 0,
      onlineRequests: 0,
      openTasks: 0,
      failUrl: '/api/v1/notifications/logs'
    })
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
