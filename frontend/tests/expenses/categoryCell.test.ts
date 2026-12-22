import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, type PropType } from 'vue'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import ExpensesPage from '#module-layers/expenses/frontend/pages/expenses/index.vue'

/**
 * #1739: the table's category column had no cell template, so each row
 * showed the stored code ("rent", "utilities") while the badges and the
 * filter on the same page translate it.
 */
const { get } = vi.hoisted(() => ({ get: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), patch: vi.fn(), put: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => `T(${key})` }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useCurrency', () => () => ({ format: (n: number) => String(n) }))

// Renders like UTable: a `#<key>-cell` slot when the page gives one,
// otherwise the raw accessor value.
const TableStub = defineComponent({
  props: {
    data: { type: Array as PropType<Record<string, unknown>[]>, default: () => [] },
    columns: { type: Array as PropType<{ accessorKey: string }[]>, default: () => [] }
  },
  setup(props, { slots }) {
    return () => h('table', props.data.map(original => h('tr', props.columns.map((col) => {
      const slot = slots[`${col.accessorKey}-cell`]
      return h('td', { 'data-col': col.accessorKey }, slot ? slot({ row: { original } }) : String(original[col.accessorKey] ?? ''))
    }))))
  }
})

describe('Expenses table category column (#1739)', () => {
  let wrapper: VueWrapper | undefined
  afterEach(() => wrapper?.unmount())

  it('shows the translated category, not the stored code', async () => {
    get.mockImplementation((url: string) =>
      Promise.resolve(url.includes('monthly')
        ? { data: [] }
        : {
            data: [{ id: 'e1', category: 'rent', amount: 100, expense_date: '2026-12-01', description: null }],
            total: 1, page: 1, page_size: 20
          })
    )
    wrapper = await mountSuspended(ExpensesPage, { shallow: true, global: { stubs: { UTable: TableStub } } })
    await flushPromises()

    expect(wrapper.find('td[data-col="category"]').text()).toBe('T(expenses.categories.rent)')
  })
})
