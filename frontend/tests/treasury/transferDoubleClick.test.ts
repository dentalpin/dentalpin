import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import TreasuryPage from '#module-layers/treasury/frontend/pages/treasury/index.vue'

/**
 * #1642: the Transfer and Correct dialog buttons had no in-flight state, so
 * a second click before the first POST answered booked the movement
 * twice, and a finished transfer left its accounts and amount in the form.
 */
const { get, post, pending } = vi.hoisted(() => {
  const pending: Array<() => void> = []
  return {
    pending,
    get: vi.fn(async (url: string) => ({ data: url === '/api/v1/treasury/accounts' ? ACCOUNTS : [] })),
    // Every POST stays pending until the test releases it.
    post: vi.fn((_url: string, _body?: unknown, _opts?: unknown) =>
      new Promise(resolve => pending.push(() => resolve({ data: [] }))))
  }
})

const ACCOUNTS = [
  { id: 'a', name: 'Caja', kind: 'cash', opening_balance: '0', is_active: true, balance: '500' },
  { id: 'b', name: 'Banco', kind: 'bank', opening_balance: '0', is_active: true, balance: '0' }
]

mockNuxtImport('useApi', () => () => ({ get, post, patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useClinic', () => () => ({ currentClinic: ref({ currency: 'EUR', timezone: 'UTC' }) }))

// CI runs without module layers, so the layer composable is not
// auto-imported there; the stub calls the mocked useApi like the real one.
vi.stubGlobal('useTreasury', () => ({
  listAccounts: async () => (await get('/api/v1/treasury/accounts')).data,
  statement: async (id: string) => (await get(`/api/v1/treasury/accounts/${id}/entries`)).data,
  createAccount: vi.fn(),
  updateAccount: vi.fn(),
  transfer: async (from: string, to: string, amount: string, memo?: string) =>
    (await post('/api/v1/treasury/transfers', { from_account_id: from, to_account_id: to, amount, memo: memo || null })),
  correct: async (id: string, amount: string, direction: string, memo: string) =>
    (await post(`/api/v1/treasury/accounts/${id}/corrections`, { amount, direction, memo }))
}))
afterAll(() => vi.unstubAllGlobals())

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const state = (w: VueWrapper) => (w.vm as any).$.setupState
// The dialog's confirm button (the dialog is teleported to <body>).
const dialogButton = (label: string) =>
  [...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button')]
    .find(b => b.textContent?.trim() === label)

const posts = (path: string) => post.mock.calls.filter(c => (c[0] as string).endsWith(path))

async function releaseAll() {
  pending.splice(0).forEach(resolve => resolve())
  await flushPromises()
}

describe('Treasury transfer / correction double click (#1642)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    post.mockClear()
  })
  afterEach(async () => {
    await releaseAll()
    wrapper?.unmount()
  })

  it('posts one transfer for two quick clicks and clears the form after it', async () => {
    wrapper = await mountSuspended(TreasuryPage)
    await flushPromises()
    const s = state(wrapper)
    s.transferFrom = 'a'
    s.transferTo = 'b'
    s.transferAmount = '100'
    s.showTransferModal = true
    await flushPromises()

    const btn = dialogButton('treasury.transfer')
    expect(btn).toBeTruthy()
    btn!.click()
    await flushPromises()
    btn!.click()
    await flushPromises()
    // A second call reaching the handler directly (e.g. Enter) is ignored too.
    s.doTransfer()
    await flushPromises()

    expect(posts('/treasury/transfers')).toHaveLength(1)
    expect(btn!.disabled).toBe(true)

    await releaseAll()
    expect(s.showTransferModal).toBe(false)
    expect(s.transferAmount).toBe('')
    expect(s.transferFrom).toBeUndefined()
    expect(s.transferTo).toBeUndefined()
  })

  it('posts one correction for two quick clicks', async () => {
    wrapper = await mountSuspended(TreasuryPage)
    await flushPromises()
    const s = state(wrapper)
    s.correctAmount = '10'
    s.correctMemo = 'cash count'
    s.showCorrectModal = true
    await flushPromises()

    const btn = dialogButton('treasury.correct')
    expect(btn).toBeTruthy()
    btn!.click()
    await flushPromises()
    btn!.click()
    await flushPromises()
    s.doCorrect()
    await flushPromises()

    expect(posts('/corrections')).toHaveLength(1)
    expect(btn!.disabled).toBe(true)
  })
})
