import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import TreasuryPage from '#module-layers/treasury/frontend/pages/treasury/index.vue'

/**
 * #1483: the statement asked for the newest 100 movements once and had no
 * way to reach older ones. It must offer "Load more" while older
 * movements exist and append them, newest first, without repeats.
 */
const { get } = vi.hoisted(() => ({ get: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useClinic', () => () => ({ currentClinic: ref({ currency: 'EUR', timezone: 'UTC' }) }))

const TOTAL = 250
const ACCOUNT = 'acc-1'
// Newest first, like the API.
const ALL = Array.from({ length: TOTAL }, (_, i) => ({
  id: `e-${String(i).padStart(3, '0')}`,
  account_id: ACCOUNT,
  group_id: `g-${i}`,
  kind: 'correction_in',
  amount: '1.00',
  at: new Date(Date.UTC(2026, 0, 1) - i * 60_000).toISOString(),
  memo: `m${i}`
}))

function respond(url: string) {
  if (url === '/api/v1/treasury/accounts') {
    return Promise.resolve({
      data: [{ id: ACCOUNT, name: 'Caja', kind: 'cash', opening_balance: '0', is_active: true, balance: String(TOTAL) }]
    })
  }
  const params = new URL(url, 'http://x').searchParams
  // On main the composable sends no query: the API default is limit=100.
  const limit = Number(params.get('limit') ?? 100)
  const offset = Number(params.get('offset') ?? 0)
  return Promise.resolve({ data: ALL.slice(offset, offset + limit) })
}

// CI runs without module layers, so the layer composable is not
// auto-imported there; the stub calls the mocked useApi like the real one.
vi.stubGlobal('useTreasury', () => ({
  listAccounts: async () => (await get('/api/v1/treasury/accounts')).data,
  statement: async (id: string, limit?: number, offset?: number) =>
    (await get(limit === undefined
      ? `/api/v1/treasury/accounts/${id}/entries`
      : `/api/v1/treasury/accounts/${id}/entries?limit=${limit}&offset=${offset ?? 0}`)).data,
  createAccount: vi.fn(),
  updateAccount: vi.fn(),
  transfer: vi.fn(),
  correct: vi.fn()
}))
afterAll(() => vi.unstubAllGlobals())

const loadMore = (w: VueWrapper) => w.find('[data-testid="treasury-load-more"]')
const shownMemos = (w: VueWrapper) =>
  w.findAll('li').map(li => li.text().match(/— (m\d+)/)?.[1]).filter(Boolean)

describe('Treasury statement Load more (#1483)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    get.mockImplementation(respond)
  })
  afterEach(() => wrapper?.unmount())

  it('reaches the oldest movement of a long statement, without repeats', async () => {
    wrapper = await mountSuspended(TreasuryPage)
    await flushPromises()

    expect(shownMemos(wrapper)).toHaveLength(100)
    expect(loadMore(wrapper).exists()).toBe(true)

    await loadMore(wrapper).trigger('click')
    await flushPromises()
    expect(shownMemos(wrapper)).toHaveLength(200)

    await loadMore(wrapper).trigger('click')
    await flushPromises()
    const memos = shownMemos(wrapper)
    expect(memos).toEqual(ALL.map(e => e.memo))
    expect(loadMore(wrapper).exists()).toBe(false)
  })

  it('hides Load more when the statement fits in one page', async () => {
    get.mockImplementation((url: string) =>
      url.includes('/entries') ? Promise.resolve({ data: ALL.slice(0, 3) }) : respond(url))
    wrapper = await mountSuspended(TreasuryPage)
    await flushPromises()

    expect(shownMemos(wrapper)).toHaveLength(3)
    expect(loadMore(wrapper).exists()).toBe(false)
  })
})
