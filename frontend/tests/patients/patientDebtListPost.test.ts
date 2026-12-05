import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { expect, it, vi } from 'vitest'
import { ref } from 'vue'
import PatientListPage from '#module-layers/patients/frontend/pages/patients/index.vue'

type Query = { filters: { q: string, status: string[], city: string, do_not_contact: boolean | null, with_debt: boolean }, page: number, pageSize: number, sort: string }
const { get, post, captured } = vi.hoisted(() => ({
  get: vi.fn(), post: vi.fn(), captured: { fetcher: null as null | ((q: Query) => Promise<unknown>) }
}))
mockNuxtImport('useApi', () => () => ({ get, post }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('usePermissions', () => () => ({ can: () => false }))
mockNuxtImport('useListQuery', () => (options: { fetcher: (q: Query) => Promise<unknown>, defaults: Query['filters'] }) => {
  captured.fetcher = options.fetcher
  return {
    filters: ref(options.defaults), page: ref(1), pageSize: ref(20), sort: ref('last_name:asc'),
    rows: ref([]), total: ref(0), totalPages: ref(0), isLoading: ref(false), error: ref(null),
    setFilter: vi.fn(), resetFilters: vi.fn(), refresh: vi.fn()
  }
})

it('sends debt-filter patient IDs in a POST body and preserves list filters', async () => {
  get.mockResolvedValueOnce({ data: { patient_ids: ['id-1', 'id-2'], truncated: false } })
  post.mockResolvedValueOnce({ data: [], total: 0 })
  const page = await mountSuspended(PatientListPage, { shallow: true })
  await captured.fetcher!({
    filters: { q: 'Ana', status: ['active'], city: '', do_not_contact: null, with_debt: true },
    page: 2, pageSize: 20, sort: 'last_name:asc'
  })
  expect(post).toHaveBeenCalledWith(expect.stringContaining('/api/v1/patients/search?'), { patient_ids: ['id-1', 'id-2'] })
  const url = post.mock.calls[0]![0] as string
  expect(url).toContain('page=2')
  expect(url).toContain('search=Ana')
  expect(url).not.toContain('patient_ids')
  page.unmount()
})
