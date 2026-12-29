import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, expect, it, vi } from 'vitest'
import RecallsPage from '../../module_layers/recalls/frontend/pages/recalls/index.vue'

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, raw: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useRoute', () => () => ({ query: { patient_id: 'synthetic-patient' } }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: { value: 'es' } }))
vi.stubGlobal('useRecalls', () => ({
  list: (filters: Record<string, unknown>) => {
    const query = new URLSearchParams()
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined) query.set(key, String(value))
    }
    return get(`/api/v1/recalls/?${query}`)
  },
  dashboardStats: () => Promise.resolve({ data: null }),
  exportCsvUrl: () => '/api/v1/recalls/export.csv'
}))
afterAll(() => vi.unstubAllGlobals())

it('opens a bare patient link with all months, all statuses and closed history', async () => {
  get.mockImplementation((url: string) => Promise.resolve(url.includes('/stats/') ? { data: null } : { data: [], total: 0, page: 1, page_size: 50 }))
  const page = await mountSuspended(RecallsPage, { shallow: true })
  await flushPromises()
  const url = get.mock.calls.map(c => c[0] as string).find(u => u.includes('/recalls/?'))!
  const query = new URL(url, 'http://synthetic').searchParams
  expect(query.get('patient_id')).toBe('synthetic-patient')
  expect(query.has('month')).toBe(false)
  expect(query.has('status')).toBe(false)
  expect(query.has('exclude_closed')).toBe(false)
  expect(query.get('include_archived_patients')).toBe('true')
  expect(query.get('include_do_not_contact')).toBe('true')
  page.unmount()
})
