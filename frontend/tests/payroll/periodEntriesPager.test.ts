import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PeriodDetailPage from '../../../backend/app/modules/payroll/frontend/pages/payroll/periods/[id].vue'

/**
 * #1460: the period detail page asked for page 1 of 50 entries and had no
 * pager, so entries 51+ of a period could not be seen, edited or deleted.
 * The page must page through ``total`` and step back a page when the last
 * entry of the last page is deleted.
 */
const { store, get, del } = vi.hoisted(() => {
  const store: { total: number } = { total: 0 }
  return {
    store,
    get: vi.fn(async (url: string, opts?: { query?: Record<string, unknown> }) => {
      if (url.endsWith('/entries')) {
        const page = Number(opts?.query?.page ?? 1)
        const size = Number(opts?.query?.page_size ?? 50)
        const start = (page - 1) * size
        const data = Array.from({ length: Math.max(0, Math.min(size, store.total - start)) }, (_, i) => ({
          id: `e-${start + i}`,
          period_id: 'per-1',
          user_id: `u-${start + i}`,
          gross: '1000.00',
          deductions: '100.00',
          net: '900.00',
          notes: null
        }))
        return { data, total: store.total, page, page_size: size }
      }
      if (url.includes('/auth/users')) {
        const data = Array.from({ length: store.total }, (_, i) => ({
          id: `u-${i}`,
          email: `s${i}@x.test`,
          first_name: 'Staff',
          last_name: `S${String(i).padStart(3, '0')}`,
          role: 'assistant'
        }))
        return { data, total: store.total, page: 1, page_size: 200 }
      }
      return { data: { id: 'per-1', month: '2026-11', status: 'draft' } }
    }),
    del: vi.fn(async (_url: string, _opts?: unknown) => {
      store.total -= 1
      return null
    })
  }
})

const api = { get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del }
mockNuxtImport('useApi', () => () => api)
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useRoute', () => () => ({ params: { id: 'per-1' }, query: {} }))

// CI runs without module layers, so the layer composable is not
// auto-imported there; this stub hits the same URLs as the real one.
vi.stubGlobal('usePayroll', () => ({
  listEntries: (periodId: string, page = 1, pageSize = 50) =>
    get(`/api/v1/payroll/periods/${periodId}/entries`, { query: { page, page_size: pageSize } }),
  listStaff: () => get('/api/v1/auth/users', { query: { page: 1, page_size: 200 } }),
  createEntry: vi.fn(),
  updateEntry: vi.fn(),
  deleteEntry: (id: string) => del(`/api/v1/payroll/entries/${id}`)
}))
afterAll(() => vi.unstubAllGlobals())

function lastEntriesQuery() {
  const call = get.mock.calls.filter(c => (c[0] as string).endsWith('/entries')).at(-1)!
  return (call[1] as { query: Record<string, unknown> }).query
}

async function mountPage() {
  const w = await mountSuspended(PeriodDetailPage)
  await flushPromises()
  return w
}

const pager = (w: VueWrapper) => w.findComponent({ name: 'UPagination' })

describe('Payroll period entries pager (#1460)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockClear()
    del.mockClear()
  })
  afterEach(() => wrapper?.unmount())

  it('pages through every entry of a period with more than one page', async () => {
    store.total = 55
    wrapper = await mountPage()

    expect(lastEntriesQuery().page).toBe(1)
    const p = pager(wrapper)
    expect(p.exists()).toBe(true)
    expect(p.props('total')).toBe(55)
    const size = Number(p.props('itemsPerPage'))
    expect(lastEntriesQuery().page_size).toBe(size)

    p.vm.$emit('update:page', 2)
    await flushPromises()
    expect(lastEntriesQuery().page).toBe(2)
    expect(wrapper.text()).toContain('S054, Staff')
    expect(wrapper.text()).not.toContain('S000, Staff')
  })

  it('shows no pager when every entry fits on one page', async () => {
    store.total = 3
    wrapper = await mountPage()
    expect(pager(wrapper).exists()).toBe(false)
    expect(wrapper.text()).toContain('S002, Staff')
  })

  it('steps back a page after deleting the last entry of the last page', async () => {
    store.total = 51
    wrapper = await mountPage()
    pager(wrapper).vm.$emit('update:page', 2)
    await flushPromises()
    expect(wrapper.text()).toContain('S050, Staff')

    const deleteButton = wrapper.findAll('button').find(b => b.text() === 'payroll.common.delete')!
    await deleteButton.trigger('click')
    await flushPromises()
    // Confirm in the modal (rendered to the body by UModal).
    const confirm = [...document.body.querySelectorAll('button')]
      .filter(b => b.textContent?.trim() === 'payroll.common.delete')
      .at(-1)! as HTMLButtonElement
    confirm.click()
    await flushPromises()

    expect(del.mock.calls.map(c => c[0])).toEqual(['/api/v1/payroll/entries/e-50'])
    expect(lastEntriesQuery().page).toBe(1)
    expect(wrapper.text()).toContain('S000, Staff')
    expect(pager(wrapper).exists()).toBe(false)
  })
})
