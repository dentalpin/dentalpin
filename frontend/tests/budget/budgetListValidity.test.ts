import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import BudgetsListPage from '#module-layers/budget/frontend/pages/budgets/index.vue'

// The server's rule (budget/service.py): a quote is expired once
// ``valid_until < clinic today``. Its last valid day is not expired, and the
// day is the clinic's calendar day, whatever the browser's zone or hour.

const { get, query } = vi.hoisted(() => ({
  get: vi.fn(),
  query: { value: {} as Record<string, string> }
}))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn().mockResolvedValue({ data: { summaries: {} } }) }))
mockNuxtImport('useRoute', () => () => ({ query: query.value, fullPath: '/budgets' }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({
  t: (k: string, p?: Record<string, unknown>) => (p ? `${k}${JSON.stringify(p)}` : k),
  locale: ref('en')
}))
mockNuxtImport('usePermissions', () => () => ({ can: () => false }))
mockNuxtImport('useClinic', () => () => ({ currentClinic: ref({ timezone: 'Europe/Madrid' }) }))
vi.stubGlobal('useBudgets', () => ({ downloadPDF: vi.fn(), deleteBudget: vi.fn() }))

const ORIGINAL_TZ = process.env.TZ

const row = (id: string, valid_until: string) => ({
  id,
  budget_number: id,
  version: 1,
  status: 'sent',
  valid_until,
  total: '100',
  patient: { id: 'p', first_name: 'A', last_name: 'B' },
  created_at: '2026-12-01T10:00:00+01:00',
  items_count: 1
})

const ROWS = [
  row('Q-yesterday', '2026-12-25'),
  row('Q-today', '2026-12-26'),
  row('Q-tomorrow', '2026-12-27'),
  row('Q-week', '2027-01-02'),
  row('Q-later', '2027-01-03')
]

// Each instant falls on 2026-12-26 in Madrid, the clinic's zone.
const CASES: Array<[string, string]> = [
  ['Europe/Madrid', '2026-12-26T09:00:00Z'], // 10:00 Madrid
  ['Europe/Madrid', '2026-12-26T22:30:00Z'], // 23:30 Madrid
  ['Asia/Tokyo', '2026-12-26T16:30:00Z'], // Tokyo already on Dec 27
  ['America/Los_Angeles', '2026-12-25T23:30:00Z'], // LA still on Dec 25
  ['UTC', '2026-12-26T12:00:00Z']
]

describe('Budget list validity badge follows the clinic calendar day', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    query.value = {}
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = undefined
    vi.useRealTimers()
    process.env.TZ = ORIGINAL_TZ
  })

  async function mountAt(tz: string, now: string) {
    process.env.TZ = tz
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(now))
    get.mockResolvedValue({ data: ROWS, total: ROWS.length })
    wrapper = await mountSuspended(BudgetsListPage, {
      global: { stubs: { BudgetStatusBadge: true, FilterEntityPicker: true, ModuleSlot: true } }
    })
    await flushPromises()
    return wrapper
  }

  function badge(text: string, id: string, next: string | null): string {
    const start = text.indexOf(id) + id.length
    const end = next ? text.indexOf(next) : text.length
    return text.slice(start, end)
  }

  it.each(CASES)('browser TZ=%s at %s', async (tz, now) => {
    const w = await mountAt(tz, now)
    const text = w.text()
    const ids = ROWS.map(r => r.id)
    const at = (id: string) => badge(text, id, ids[ids.indexOf(id) + 1] ?? null)

    expect(at('Q-yesterday')).toContain('budget.validity.expired')
    expect(at('Q-today')).toContain('budget.validity.expiresToday')
    expect(at('Q-today')).not.toContain('budget.validity.expired')
    expect(at('Q-tomorrow')).toContain('budget.validity.expiresIn{"days":1}')
    expect(at('Q-week')).toContain('budget.validity.expiresIn{"days":7}')
    expect(at('Q-later')).not.toContain('budget.validity')
  })

  it.each(CASES)('expiring filter sends the clinic week (browser TZ=%s at %s)', async (tz, now) => {
    query.value = { validity: 'expiring' }
    await mountAt(tz, now)
    const url = get.mock.calls.map(c => String(c[0])).find(u => u.startsWith('/api/v1/budget/budgets'))
    expect(url).toBeDefined()
    const params = new URL(url!, 'http://x').searchParams
    expect(params.get('valid_until_after')).toBe('2026-12-26')
    expect(params.get('valid_until_before')).toBe('2027-01-02')
  })
})
