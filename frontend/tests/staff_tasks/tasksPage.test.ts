import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import TasksPage from '#module-layers/staff_tasks/frontend/pages/tasks/index.vue'
import { PERMISSIONS } from '~/config/permissions'

const { apiGet, routerReplace, routeQuery } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  routerReplace: vi.fn(),
  routeQuery: { current: {} as Record<string, string> }
}))

mockNuxtImport('useApi', () => () => ({
  get: apiGet,
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  del: vi.fn()
}))

mockNuxtImport('usePermissions', () => () => ({
  can: (permission: string) => permission === PERMISSIONS.staffTasks.read || permission === PERMISSIONS.staffTasks.write
}))

mockNuxtImport('useRoute', () => () => ({
  query: routeQuery.current
}))

mockNuxtImport('useRouter', () => () => ({
  replace: routerReplace
}))

mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('es')
}))

mockNuxtImport('useToast', () => () => ({
  add: vi.fn()
}))

beforeEach(() => {
  apiGet.mockReset()
  routerReplace.mockReset()
  routeQuery.current = {}
  apiGet.mockResolvedValue({ data: [], total: 0, page: 1, page_size: 20 })
})

describe('/tasks page URL status filter', () => {
  it('reads ?status=open from the URL and requests task_status=open from the API', async () => {
    routeQuery.current = { status: 'open' }
    const wrapper = await mountSuspended(TasksPage)
    await flushPromises()
    try {
      expect(apiGet).toHaveBeenCalled()
      const firstUrl = (apiGet.mock.calls[0] as [string])[0]
      const parsed = new URL(firstUrl, 'http://localhost')
      expect(parsed.pathname).toBe('/api/v1/staff_tasks/')
      expect(parsed.searchParams.get('task_status')).toBe('open')
    } finally {
      wrapper.unmount()
    }
  })

  it('defaults to all tasks when ?status is missing or invalid', async () => {
    routeQuery.current = { status: 'not_a_real_status' }
    const wrapper = await mountSuspended(TasksPage)
    await flushPromises()
    try {
      expect(apiGet).toHaveBeenCalled()
      const firstUrl = (apiGet.mock.calls[0] as [string])[0]
      const parsed = new URL(firstUrl, 'http://localhost')
      expect(parsed.searchParams.get('task_status')).toBeNull()
    } finally {
      wrapper.unmount()
    }
  })
})
