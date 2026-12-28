import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import BillingPage from '../../../backend/app/modules/reports/frontend/pages/reports/billing.vue'
import BudgetsPage from '../../../backend/app/modules/reports/frontend/pages/reports/budgets.vue'
import SchedulingPage from '../../../backend/app/modules/reports/frontend/pages/reports/scheduling.vue'

/**
 * #1936: the billing, budgets and scheduling reports ignored the period a
 * dashboard link carried and always opened on the current month.
 */
const { calls } = vi.hoisted(() => ({ calls: [] as Array<[string, unknown[]]> }))

mockNuxtImport('useRoute', () => () => ({
  path: '/reports/x',
  params: {},
  query: { date_from: '2026-01-01', date_to: '2026-06-30' }
}))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true, canAny: () => true, isAdmin: ref(true) }))
mockNuxtImport('useCurrency', () => () => ({ format: (n: number) => `EUR ${Number(n).toFixed(2)}` }))

// CI's frontend-test runs without module layers: stand in for the layer
// composable. Every fetcher records its arguments and answers empty
// (null for the single-object reports, [] for the lists).
const SINGLE = new Set([
  'fetchBillingSummary', 'fetchBudgetSummary', 'fetchSchedulingSummary', 'fetchFirstVisits',
  'fetchWaitingTimes', 'fetchPunctuality', 'fetchDurationVariance', 'fetchFunnel'
])
const recorder = new Proxy({}, {
  get(_t, name: string) {
    if (name === 'fetchFailed') return ref(false)
    if (name === 'resetFetchFailed') return () => {}
    if (name.startsWith('format') || name.startsWith('get')) return () => ''
    return async (...args: unknown[]) => {
      calls.push([name, args])
      if (name === 'fetchOverdueInvoices') return { data: [], total: 0, total_balance_due: 0 }
      return SINGLE.has(name) ? null : []
    }
  }
})
vi.stubGlobal('useReports', () => recorder)
mockNuxtImport('useClinic', () => () => ({ cabinets: ref([]), currentClinic: ref(null) }))
mockNuxtImport('useProfessionals', () => () => ({
  professionals: ref([]),
  fetchProfessionals: async () => [],
  getProfessionalColor: () => '',
  getProfessionalInitials: () => '',
  getProfessionalFullName: () => ''
}))

describe('detail reports opened from a dashboard link (#1936)', () => {
  it.each([
    ['billing', BillingPage, 'fetchBillingSummary'],
    ['budgets', BudgetsPage, 'fetchBudgetSummary'],
    ['scheduling', SchedulingPage, 'fetchSchedulingSummary']
  ])('%s loads the linked period', async (_name, Page, fetcher) => {
    calls.length = 0
    await mountSuspended(Page as never)
    await flushPromises()
    const call = calls.find(([n]) => n === fetcher)
    expect(call?.[1].slice(0, 2)).toEqual(['2026-01-01', '2026-06-30'])
  })
})
