import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import DocumentsPage from '../../module_layers/documents/frontend/pages/documents/index.vue'
import { useManagedDocuments } from '../../module_layers/documents/frontend/composables/useManagedDocuments'

// #1559: the documents list reloaded with
// `watch([filterType, filterStatus, currentPage])` and kept the current page
// on a filter change. From page 3, a type or status with 4 documents asked
// for page 3 of it: an empty list and no pager (`v-if="totalPages > 1"`).
// A filter change starts at page 1, with one request.

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

// CI registers no module layers, so the layer composable is not auto-imported
// there: hand the page the real one (it is the auto-import otherwise).
vi.stubGlobal('useManagedDocuments', useManagedDocuments)
afterAll(() => vi.unstubAllGlobals())

const stubs = { DocumentCreateModal: true }

type Q = { page?: number, document_type?: string, status?: string }

beforeEach(() => {
  get.mockReset()
  get.mockImplementation(async (_url: string, opts?: { query?: Q }) => {
    const q = opts?.query ?? {}
    const total = q.document_type || q.status ? 4 : 100
    const page = Number(q.page ?? 1)
    const n = Math.max(0, Math.min(20, total - (page - 1) * 20))
    const data = Array.from({ length: n }, (_, i) => ({
      id: `d${(page - 1) * 20 + i}`, title: `Doc ${i}`, document_type: 'referral', status: 'draft',
      created_at: '2026-12-01T10:00:00Z'
    }))
    return { data, total, page, page_size: 20 }
  })
})

const requests = () => get.mock.calls.map(([, opts]) => {
  const q = (opts as { query: Q }).query
  return `${q.document_type ?? '-'}/${q.status ?? '-'}:${q.page}`
})

async function mountOnPage3(): Promise<VueWrapper> {
  const wrapper = await mountSuspended(DocumentsPage, { global: { stubs } })
  await flushPromises()
  wrapper.findComponent({ name: 'UPagination' }).vm.$emit('update:page', 3)
  await flushPromises()
  return wrapper
}

describe('documents list filters (#1559)', () => {
  it('a type change from page 3 asks for page 1, once', async () => {
    const wrapper = await mountOnPage3()
    wrapper.findAllComponents({ name: 'USelect' })[0]!.vm.$emit('update:modelValue', 'referral')
    await flushPromises()

    expect(requests()).toEqual(['-/-:1', '-/-:3', 'referral/-:1'])
    wrapper.unmount()
  })

  it('a status change from page 3 asks for page 1, once', async () => {
    const wrapper = await mountOnPage3()
    wrapper.findAllComponents({ name: 'USelect' })[1]!.vm.$emit('update:modelValue', 'draft')
    await flushPromises()

    expect(requests()).toEqual(['-/-:1', '-/-:3', '-/draft:1'])
    wrapper.unmount()
  })

  it('a filter change on page 1 loads once', async () => {
    const wrapper = await mountSuspended(DocumentsPage, { global: { stubs } })
    await flushPromises()
    wrapper.findAllComponents({ name: 'USelect' })[0]!.vm.$emit('update:modelValue', 'referral')
    await flushPromises()

    expect(requests()).toEqual(['-/-:1', 'referral/-:1'])
    wrapper.unmount()
  })
})
