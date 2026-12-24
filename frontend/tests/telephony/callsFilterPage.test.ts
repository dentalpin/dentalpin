import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CallsPage from '#module-layers/telephony/frontend/pages/calls/index.vue'

// #1559: the calls list reloaded with `watch([page, statusFilter], load)` and
// kept the current page on a filter change. From page 3, "Missed" with 4 rows
// asked for page 3 of the missed calls: an empty table, and the pager
// (`v-if="total > pageSize"`) gone too. A filter change starts at page 1.

const LIST = '/api/v1/telephony/calls'
const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

beforeEach(() => {
  get.mockReset()
  get.mockImplementation(async (url: string, opts?: { query?: { page?: number, status?: string } }) => {
    if (String(url) !== LIST) return { data: [] }
    const q = opts?.query ?? {}
    const total = q.status === 'missed' ? 4 : 100
    const page = Number(q.page ?? 1)
    const n = Math.max(0, Math.min(20, total - (page - 1) * 20))
    const data = Array.from({ length: n }, (_, i) => ({
      id: `c${(page - 1) * 20 + i}`, status: 'missed', direction: 'inbound',
      from_number: '+34600000000', to_number: '+34910000000', started_at: '2026-12-01T10:00:00Z', duration_seconds: 10
    }))
    return { data, total, page, page_size: 20 }
  })
})

const requests = () => get.mock.calls
  .filter(([url]) => String(url) === LIST)
  .map(([, opts]) => `${opts?.query?.status ?? 'all'}:${opts?.query?.page}`)

describe('calls status filter (#1559)', () => {
  it('a filter change from page 3 asks for page 1, once', async () => {
    const wrapper = await mountSuspended(CallsPage)
    await flushPromises()
    wrapper.findComponent({ name: 'UPagination' }).vm.$emit('update:page', 3)
    await flushPromises()
    wrapper.findAllComponents({ name: 'USelect' })[0]!.vm.$emit('update:modelValue', 'missed')
    await flushPromises()

    expect(requests()).toEqual(['all:1', 'all:3', 'missed:1'])
    wrapper.unmount()
  })

  it('a filter change on page 1 loads once', async () => {
    const wrapper = await mountSuspended(CallsPage)
    await flushPromises()
    wrapper.findAllComponents({ name: 'USelect' })[0]!.vm.$emit('update:modelValue', 'missed')
    await flushPromises()

    expect(requests()).toEqual(['all:1', 'missed:1'])
    wrapper.unmount()
  })
})
