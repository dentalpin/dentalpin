import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Page from '#module-layers/sdi_it/frontend/components/SdiItRecordsPage.vue'

// #1559: the SDI records list reloaded with `watch([page, stateFilter], load)` and
// kept the current page on a filter change. From page 3, "rejected" with 4 rows
// asked for page 3 of the rejected records: an empty table, and the pager
// (`v-if="total > pageSize"`) gone too. A filter change starts at page 1.

const LIST = '/api/v1/sdi_it/records'
const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

beforeEach(() => {
  get.mockReset()
  get.mockImplementation(async (url: string, opts?: { query?: { page?: number, state?: string } }) => {
    if (String(url) !== LIST) return { data: [] }
    const q = opts?.query ?? {}
    const total = q.state === 'rejected' ? 4 : 100
    const page = Number(q.page ?? 1)
    const n = Math.max(0, Math.min(20, total - (page - 1) * 20))
    const data = Array.from({ length: n }, (_, i) => ({
      id: `s${(page - 1) * 20 + i}`, state: 'rejected', invoice_id: `i${i}`, transport: 'manual',
      created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z'
    }))
    return { data, total, page, page_size: 20 }
  })
})

const requests = () => get.mock.calls
  .filter(([url]) => String(url) === LIST)
  .map(([, opts]) => `${opts?.query?.state ?? 'all'}:${opts?.query?.page}`)

describe('SDI records state filter (#1559)', () => {
  it('a filter change from page 3 asks for page 1, once', async () => {
    const wrapper = await mountSuspended(Page)
    await flushPromises()
    wrapper.findComponent({ name: 'UPagination' }).vm.$emit('update:page', 3)
    await flushPromises()
    wrapper.findAllComponents({ name: 'USelect' })[0]!.vm.$emit('update:modelValue', 'rejected')
    await flushPromises()

    expect(requests()).toEqual(['all:1', 'all:3', 'rejected:1'])
    wrapper.unmount()
  })

  it('a filter change on page 1 loads once', async () => {
    const wrapper = await mountSuspended(Page)
    await flushPromises()
    wrapper.findAllComponents({ name: 'USelect' })[0]!.vm.$emit('update:modelValue', 'rejected')
    await flushPromises()

    expect(requests()).toEqual(['all:1', 'rejected:1'])
    wrapper.unmount()
  })
})
