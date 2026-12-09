import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import DocumentGallery from '../../module_layers/media/frontend/components/media/DocumentGallery.vue'
import { useDocuments } from '../../module_layers/media/frontend/composables/useDocuments'

// #1480: changing the type filter kept the current page. On page 3 of all
// documents, picking a type with fewer than 25 documents asked for page 3 of
// that type: an empty list ("No documents yet") and, with one page or less,
// no pager to get back. A filter change must start again from page 1.

interface Doc { id: string, document_type: string }

// 36 documents (3 pages of 12); only 2 are consents.
const ALL: Doc[] = Array.from({ length: 36 }, (_, i) => ({
  id: `doc-${String(i).padStart(2, '0')}`,
  document_type: i < 2 ? 'consent' : 'report'
}))

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({
  get,
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  del: vi.fn(),
  raw: vi.fn(async () => ({ ok: false }))
}))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('en')
}))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

// CI registers no module layers, so `useDocuments` is not auto-imported
// there: hand the gallery the real composable (it is the auto-import otherwise).
vi.stubGlobal('useDocuments', useDocuments)
afterAll(() => vi.unstubAllGlobals())

// Layer components: stand-ins registered both ways (stub with layers,
// global component without).
const CardStub = defineComponent({
  name: 'DocumentCard',
  props: { document: { type: Object, required: true } },
  setup(props) {
    return () => h('div', { 'data-testid': 'document-card' }, (props.document as Doc).id)
  }
})
const Empty = (name: string) => defineComponent({ name, setup: () => () => h('div') })
const comps = { DocumentCard: CardStub, DocumentUpload: Empty('DocumentUpload'), DocumentViewer: Empty('DocumentViewer') }

function serve(_url: string, opts: { query: Record<string, unknown> }) {
  const { page, page_size: size, document_type: type } = opts.query as { page: number, page_size: number, document_type?: string }
  const rows = type ? ALL.filter(d => d.document_type === type) : ALL
  return { data: rows.slice((page - 1) * size, page * size), total: rows.length, page, page_size: size }
}

function requests() {
  return get.mock.calls.map(([, opts]) => {
    const q = (opts as { query: Record<string, unknown> }).query
    return `${q.document_type ?? 'all'}:${q.page}`
  })
}

const cards = (w: VueWrapper) => w.findAll('[data-testid="document-card"]').map(c => c.text())

async function mountGallery() {
  const wrapper = await mountSuspended(DocumentGallery, {
    props: { patientId: 'pat-1' },
    global: { components: comps, stubs: comps }
  })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  get.mockReset()
  get.mockImplementation(async (url: string, opts: { query: Record<string, unknown> }) => serve(url, opts))
})

describe('DocumentGallery type filter (#1480)', () => {
  it('a filter change from page 3 shows page 1 of the filtered list', async () => {
    const wrapper = await mountGallery()
    expect(cards(wrapper)).toHaveLength(12)

    await wrapper.findComponent({ name: 'UPagination' }).vm.$emit('update:page', 3)
    await flushPromises()
    expect(cards(wrapper)[0]).toBe('doc-24')

    await wrapper.findComponent({ name: 'USelectMenu' }).vm.$emit('update:modelValue', 'consent')
    await flushPromises()

    expect(requests().at(-1)).toBe('consent:1')
    expect(cards(wrapper)).toEqual(['doc-00', 'doc-01'])
    expect(wrapper.text()).not.toContain('documents.empty')
    // One request per change: the reset does not fetch the stale page too.
    expect(requests()).toEqual(['all:1', 'all:3', 'consent:1'])
  })
})
