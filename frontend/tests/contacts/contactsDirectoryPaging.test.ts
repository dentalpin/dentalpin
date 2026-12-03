import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import ContactsPage from '#module-layers/contacts/frontend/pages/contacts/index.vue'

/**
 * #1404: the directory asked for page 1 of 100 and ignored ``total``, so
 * a clinic with more than 100 contacts never saw the rest. The page must
 * page through ``total`` and restart from page 1 when a filter changes.
 */
const { get } = vi.hoisted(() => ({ get: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

const TOTAL = 105

function respond(url: string) {
  const params = new URL(url, 'http://x').searchParams
  const page = Number(params.get('page'))
  const size = Number(params.get('page_size'))
  const start = (page - 1) * size
  const data = Array.from({ length: Math.max(0, Math.min(size, TOTAL - start)) }, (_, i) => ({
    id: `c-${start + i}`,
    name: `Lab ${String(start + i).padStart(3, '0')}`,
    contact_type: 'lab'
  }))
  return Promise.resolve({ data, total: TOTAL, page, page_size: size })
}

function lastQuery() {
  const url = get.mock.calls.at(-1)![0] as string
  return new URL(url, 'http://x').searchParams
}

const pager = (w: VueWrapper) => w.findComponent({ name: 'UPagination' })

describe('Contacts directory paging (#1404)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    get.mockImplementation(respond)
  })
  afterEach(() => wrapper?.unmount())

  it('shows a pager over the total and loads the next page', async () => {
    wrapper = await mountSuspended(ContactsPage, { shallow: true })
    await flushPromises()

    expect(lastQuery().get('page')).toBe('1')
    const p = pager(wrapper)
    expect(p.exists()).toBe(true)
    expect(p.props('total')).toBe(TOTAL)
    const size = Number(p.props('itemsPerPage'))
    expect(Number(lastQuery().get('page_size'))).toBe(size)

    // Every contact is reachable: the last page holds the last row.
    const lastPage = Math.ceil(TOTAL / size)
    p.vm.$emit('update:page', lastPage)
    await flushPromises()
    expect(lastQuery().get('page')).toBe(String(lastPage))
    const res = await get.mock.results.at(-1)!.value
    expect(res.data.at(-1).name).toBe('Lab 104')
  })

  it('returns to page 1 when the search changes', async () => {
    wrapper = await mountSuspended(ContactsPage, { shallow: true })
    await flushPromises()
    pager(wrapper).vm.$emit('update:page', 3)
    await flushPromises()
    expect(lastQuery().get('page')).toBe('3')

    const calls = get.mock.calls.length
    await wrapper.findComponent({ name: 'UInput' }).vm.$emit('update:modelValue', 'lab 1')
    await flushPromises()

    expect(get.mock.calls.length).toBe(calls + 1)
    expect(lastQuery().get('page')).toBe('1')
    expect(lastQuery().get('search')).toBe('lab 1')
  })
})
