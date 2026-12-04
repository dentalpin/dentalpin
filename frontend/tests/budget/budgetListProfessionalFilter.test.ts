import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import BudgetsListPage from '#module-layers/budget/frontend/pages/budgets/index.vue'

type Option = { id: string, label: string, sublabel?: string }

const { get, captured } = vi.hoisted(() => ({
  get: vi.fn(),
  captured: { fetcher: null as null | ((q: string) => Promise<Option[]>) }
}))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn() }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('usePermissions', () => () => ({ can: () => false }))
// useBudgets lives in the budget layer (not auto-imported when CI runs without layers).
vi.stubGlobal('useBudgets', () => ({ downloadPDF: vi.fn(), deleteBudget: vi.fn() }))

// The professional filter is the only FilterEntityPicker on the page;
// capture its fetcher so the test can call it with typed text.
const FilterEntityPicker = defineComponent({
  props: { fetcher: { type: Function, required: true } },
  setup(props) {
    captured.fetcher = props.fetcher as (q: string) => Promise<Option[]>
    return () => h('div')
  }
})

const PROFESSIONALS = [
  { id: 'u-1', first_name: 'Sarah', last_name: 'Johnson', email: 'sarah@clinic.test' },
  { id: 'u-2', first_name: 'Michael', last_name: 'Williams', email: 'mw@clinic.test' }
]

describe('Budget list professional filter (#1376)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    captured.fetcher = null
    get.mockReset()
    // The endpoint has no search parameter: it always answers the full list.
    get.mockImplementation(async (url: string) => {
      if (url.startsWith('/api/v1/auth/professionals')) return { data: PROFESSIONALS }
      return { data: [], total: 0 }
    })
  })
  afterEach(() => wrapper?.unmount())

  async function fetchFor(q: string) {
    wrapper = await mountSuspended(BudgetsListPage, {
      global: { stubs: { FilterEntityPicker, ModuleSlot: true } }
    })
    await flushPromises()
    expect(captured.fetcher).toBeTypeOf('function')
    return (await captured.fetcher!(q)).map(o => o.label)
  }

  it('lists every professional when nothing is typed', async () => {
    expect(await fetchFor('')).toEqual(['Sarah Johnson', 'Michael Williams'])
  })

  it('narrows the options to the typed name, case-insensitively', async () => {
    expect(await fetchFor('johN')).toEqual(['Sarah Johnson'])
  })

  it('matches on the email shown as sublabel', async () => {
    expect(await fetchFor('mw@')).toEqual(['Michael Williams'])
  })

  it('returns no options when nothing matches', async () => {
    expect(await fetchFor('zzzz')).toEqual([])
  })
})
