import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import TreasuryPage from '#module-layers/treasury/frontend/pages/treasury/index.vue'

/**
 * #1731: the amount inputs only read dots as thousands separators when a
 * comma was also typed, so "1.250" (Spanish for 1250) was sent as-is and
 * the API booked 1.25. The page must send the amount the user meant.
 */
const { get, post } = vi.hoisted(() => ({
  get: vi.fn(async (url: string) => ({ data: url === '/api/v1/treasury/accounts' ? ACCOUNTS : [] })),
  post: vi.fn(async (_url: string, _body?: unknown, _opts?: unknown) => ({ data: [] }))
}))

const ACCOUNTS = [
  { id: 'a', name: 'Caja', kind: 'cash', opening_balance: '0', is_active: true, balance: '5000' },
  { id: 'b', name: 'Banco', kind: 'bank', opening_balance: '0', is_active: true, balance: '0' }
]

mockNuxtImport('useApi', () => () => ({ get, post, patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('es') }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useClinic', () => () => ({ currentClinic: ref({ currency: 'EUR', timezone: 'UTC' }) }))

// CI runs without module layers, so the layer composable is not
// auto-imported there; the stub calls the mocked useApi like the real one.
vi.stubGlobal('useTreasury', () => ({
  listAccounts: async () => (await get('/api/v1/treasury/accounts')).data,
  statement: async (id: string) => (await get(`/api/v1/treasury/accounts/${id}/entries`)).data,
  createAccount: async (name: string, kind: string, opening?: string) =>
    (await post('/api/v1/treasury/accounts', opening ? { name, kind, opening_balance: opening } : { name, kind })),
  updateAccount: vi.fn(),
  transfer: async (from: string, to: string, amount: string, memo?: string) =>
    (await post('/api/v1/treasury/transfers', { from_account_id: from, to_account_id: to, amount, memo: memo || null })),
  correct: async (id: string, amount: string, direction: string, memo: string) =>
    (await post(`/api/v1/treasury/accounts/${id}/corrections`, { amount, direction, memo }))
}))
afterAll(() => vi.unstubAllGlobals())

// The body of the one POST sent to a path ending in ``path``.
const body = (path: string) => {
  const calls = post.mock.calls.filter(c => (c[0] as string).endsWith(path))
  expect(calls).toHaveLength(1)
  return calls[0]![1] as Record<string, unknown>
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const state = (w: VueWrapper) => (w.vm as any).$.setupState

const CASES: Array<[string, string]> = [
  ['1.250', '1250'],
  ['1,250', '1250'],
  ['1.000', '1000'],
  ['12.500.000', '12500000'],
  ['1.234,50', '1234.50'],
  ['1,234.50', '1234.50'],
  ['25,50', '25.50'],
  ['25.5', '25.5'],
  ['100', '100'],
  ['0,250', '0.250']
]

describe('Treasury amount input (#1731)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    post.mockClear()
  })
  afterEach(() => wrapper?.unmount())

  it.each(CASES)('transfer of %s sends %s', async (typed, sent) => {
    wrapper = await mountSuspended(TreasuryPage)
    await flushPromises()
    const s = state(wrapper)
    s.transferFrom = 'a'
    s.transferTo = 'b'
    s.transferAmount = typed
    await s.doTransfer()
    await flushPromises()
    expect(body('/treasury/transfers').amount).toBe(sent)
  })

  it('correction and opening balance read thousands the same way', async () => {
    wrapper = await mountSuspended(TreasuryPage)
    await flushPromises()
    const s = state(wrapper)
    s.correctAmount = '2.500'
    s.correctMemo = 'arqueo'
    await s.doCorrect()
    s.newName = 'Caja 2'
    s.newOpening = '1.500'
    await s.create()
    await flushPromises()
    expect(body('/corrections').amount).toBe('2500')
    expect(body('/treasury/accounts').opening_balance).toBe('1500')
  })
})
