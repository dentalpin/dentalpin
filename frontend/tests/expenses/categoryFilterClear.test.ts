import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import ExpensesPage from '#module-layers/expenses/frontend/pages/expenses/index.vue'

/**
 * #1672: the category filter listed only the eight categories, and USelect
 * has no empty option, so once a category was picked the list could not
 * go back to all categories without a reload. The filter must offer an
 * "all" item that drops the ``category`` param.
 */
const { get } = vi.hoisted(() => ({ get: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), patch: vi.fn(), put: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

function lastListQuery() {
  const url = get.mock.calls.map(c => c[0] as string).filter(u => !u.includes('monthly')).at(-1)!
  return new URL(url, 'http://x').searchParams
}

const filter = (w: VueWrapper) => w.findComponent({ name: 'USelect' })

describe('Expenses category filter can be cleared (#1672)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    get.mockImplementation((url: string) =>
      Promise.resolve(url.includes('monthly')
        ? { data: [] }
        : { data: [], total: 0, page: 1, page_size: 20 })
    )
  })
  afterEach(() => wrapper?.unmount())

  it('offers an "all categories" item that removes the category param', async () => {
    wrapper = await mountSuspended(ExpensesPage, { shallow: true })
    await flushPromises()
    expect(lastListQuery().has('category')).toBe(false)

    const select = filter(wrapper)
    const items = select.props('items') as { value: string, label: string }[]
    const all = items.find(i => i.label === 'expenses.allCategories')
    expect(all, 'filter has an "all categories" item').toBeDefined()
    expect(select.props('modelValue')).toBe(all!.value)

    select.vm.$emit('update:modelValue', 'rent')
    await flushPromises()
    expect(lastListQuery().get('category')).toBe('rent')

    select.vm.$emit('update:modelValue', all!.value)
    await flushPromises()
    expect(lastListQuery().has('category')).toBe(false)
  })
})
