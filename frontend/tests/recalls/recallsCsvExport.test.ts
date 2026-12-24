import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import RecallsPage from '../../module_layers/recalls/frontend/pages/recalls/index.vue'

/**
 * #1551: the patient summary opens the call list with ``?patient_id=``,
 * but Export CSV built its URL without it, so the file held every recall
 * of the clinic instead of the rows on screen.
 */
const { get, raw } = vi.hoisted(() => ({ get: vi.fn(), raw: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, raw, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: { value: 'es' } }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
// Opened from the patient summary's "See recalls" link.
mockNuxtImport('useRoute', () => () => ({
  query: { patient_id: 'p-1', status: 'pending', month: '2027-01-01' }
}))

function withQuery(base: string, filters: Record<string, unknown>) {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(filters)) {
    if (v !== undefined && v !== null && v !== '') qs.append(k, String(v))
  }
  return `${base}?${qs.toString()}`
}

// CI runs without module layers: stub the layer composable with the same
// URL building as the real one.
vi.stubGlobal('useRecalls', () => ({
  list: (filters: Record<string, unknown>) => get(withQuery('/api/v1/recalls/', filters)),
  dashboardStats: () => get('/api/v1/recalls/stats/dashboard'),
  exportCsvUrl: (filters: Record<string, unknown>, locale?: string) =>
    withQuery('/api/v1/recalls/export.csv', { ...filters, locale })
}))
afterAll(() => vi.unstubAllGlobals())

const ListStub = defineComponent({
  name: 'RecallList',
  props: { items: { type: Array, default: () => [] }, isLoading: Boolean },
  setup: () => () => h('div')
})
const MonthStub = defineComponent({ name: 'MonthPickerDropdown', setup: () => () => h('div') })

describe('Recalls CSV export (#1551)', () => {
  beforeEach(() => {
    get.mockReset()
    get.mockImplementation((url: string) =>
      Promise.resolve(url.includes('/stats/') ? { data: null } : { data: [], total: 0, page: 1, page_size: 50 })
    )
    raw.mockReset()
    raw.mockResolvedValue({ ok: true, blob: () => Promise.resolve(new Blob(['x'])) })
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
  })
  afterEach(() => vi.restoreAllMocks())

  it('exports with the same filters as the list, including the patient', async () => {
    const wrapper = await mountSuspended(RecallsPage, {
      shallow: true,
      global: {
        components: { RecallList: ListStub, MonthPickerDropdown: MonthStub },
        stubs: { RecallList: ListStub, MonthPickerDropdown: MonthStub }
      }
    })
    await flushPromises()

    const listUrl = get.mock.calls.map(c => c[0] as string).find(u => !u.includes('/stats/'))!
    const listed = new URL(listUrl, 'http://x').searchParams
    expect(listed.get('patient_id')).toBe('p-1')

    const exportButton = wrapper.findAllComponents({ name: 'UButton' })
      .find(b => b.props('icon') === 'i-lucide-download')!
    await exportButton.vm.$emit('click')
    await flushPromises()

    expect(raw).toHaveBeenCalledTimes(1)
    const exported = new URL(raw.mock.calls[0]![0] as string, 'http://x')
    expect(exported.pathname).toBe('/api/v1/recalls/export.csv')
    expect(exported.searchParams.get('patient_id')).toBe('p-1')
    // #1828: the file writes reason / priority / status in the UI language.
    expect(exported.searchParams.get('locale')).toBe('es')
    exported.searchParams.delete('locale')
    listed.delete('page')
    listed.delete('page_size')
    expect(Object.fromEntries(exported.searchParams)).toEqual(Object.fromEntries(listed))
    wrapper.unmount()
  })
})
