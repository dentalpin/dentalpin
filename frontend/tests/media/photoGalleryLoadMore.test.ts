import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import PhotoGallery from '../../module_layers/media/frontend/components/media/PhotoGallery.vue'
import { usePhotos } from '../../module_layers/media/frontend/composables/usePhotos'

// #1457: the gallery asked for page 1 (60 photos) and never for page 2, so
// on a patient with more photos the oldest ones (the "before" shots) could
// not be opened, nor offered as before/after partners. "Load more" now
// appends the next page; the lightbox gets the whole loaded set; a filter
// change starts again from page 1.

interface Photo { id: string, media_category: string, paired_document_id: string | null }

// 70 photos, newest first; the 20 oldest are X-rays.
const ALL: Photo[] = Array.from({ length: 70 }, (_, i) => ({
  id: `ph-${String(i).padStart(2, '0')}`,
  media_category: i < 50 ? 'intraoral' : 'xray',
  paired_document_id: null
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
  t: (key: string, params?: Record<string, unknown>) =>
    params && typeof params === 'object' ? `${key}:${JSON.stringify(params)}` : key,
  locale: ref('en')
}))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

// CI registers no module layers, so `usePhotos` is not auto-imported there:
// hand the gallery the real composable (it is the auto-import otherwise).
vi.stubGlobal('usePhotos', usePhotos)
afterAll(() => vi.unstubAllGlobals())

// The lightbox is a layer component too: a stand-in that records what the
// gallery hands it, registered both ways (stub with layers, global without).
const lightboxDocs = ref<Photo[]>([])
const LightboxStub = defineComponent({
  name: 'PhotoLightbox',
  props: { documents: { type: Array, default: () => [] }, open: Boolean, startId: { type: String, default: null }, enablePairing: Boolean },
  setup(props) {
    return () => {
      lightboxDocs.value = props.documents as Photo[]
      return h('div', { 'data-testid': 'lightbox-stub' })
    }
  }
})
const CardStub = defineComponent({
  name: 'PhotoCard',
  props: { document: { type: Object, required: true } },
  setup(props) {
    return () => h('div', { 'data-testid': 'photo-card' }, (props.document as Photo).id)
  }
})
const EmptyStub = defineComponent({ name: 'PhotoUpload', setup: () => () => h('div') })
const comps = { PhotoLightbox: LightboxStub, PhotoCard: CardStub, PhotoUpload: EmptyStub }

function serve(url: string) {
  const q = new URL(url, 'http://x').searchParams
  const page = Number(q.get('page'))
  const size = Number(q.get('page_size'))
  const cat = q.get('media_category')
  const rows = cat ? ALL.filter(p => p.media_category === cat) : ALL
  return { data: rows.slice((page - 1) * size, page * size), total: rows.length, page, page_size: size }
}

function pagesRequested() {
  return get.mock.calls.map(([url]) => {
    const q = new URL(url as string, 'http://x').searchParams
    return `${q.get('media_category') ?? 'all'}:${q.get('page')}`
  })
}

async function mountGallery() {
  const wrapper = await mountSuspended(PhotoGallery, {
    props: { patientId: 'pat-1' },
    global: { components: comps, stubs: comps }
  })
  await flushPromises()
  return wrapper
}

const loadMoreButton = (w: Awaited<ReturnType<typeof mountGallery>>) =>
  w.find('[data-testid="photo-gallery-load-more"]')

beforeEach(() => {
  get.mockReset()
  get.mockImplementation(async (url: string) => serve(url))
  lightboxDocs.value = []
  for (const p of ALL) p.paired_document_id = null
})

describe('PhotoGallery load more (#1457)', () => {
  it('reaches every photo: "Load more" appends page 2 and the lightbox gets all of them', async () => {
    const wrapper = await mountGallery()
    expect(wrapper.findAll('[data-testid="photo-card"]')).toHaveLength(60)
    const button = loadMoreButton(wrapper)
    expect(button.exists()).toBe(true)
    expect(wrapper.text()).toContain('photoGallery.showingOf:{"count":60,"total":70}')
    await button.trigger('click')
    await flushPromises()

    expect(pagesRequested()).toEqual(['all:1', 'all:2'])
    const cards = wrapper.findAll('[data-testid="photo-card"]').map(c => c.text())
    expect(cards).toHaveLength(70)
    expect(cards.at(-1)).toBe('ph-69') // the oldest photo is now on screen
    expect(lightboxDocs.value.map(p => p.id)).toEqual(ALL.map(p => p.id))
    // Everything is loaded: no button, no "Showing x of y".
    expect(loadMoreButton(wrapper).exists()).toBe(false)
    expect(wrapper.text()).not.toContain('photoGallery.showingOf')
  })

  it('a filter change starts again from page 1', async () => {
    const wrapper = await mountGallery()
    await loadMoreButton(wrapper).trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[data-testid="photo-card"]')).toHaveLength(70)

    const xray = wrapper.findAll('button').find(b => b.text() === 'photoGallery.cat.xray')
    expect(xray).toBeTruthy()
    await xray!.trigger('click')
    await flushPromises()

    expect(pagesRequested()).toEqual(['all:1', 'all:2', 'xray:1'])
    const cards = wrapper.findAll('[data-testid="photo-card"]').map(c => c.text())
    expect(cards).toEqual(ALL.filter(p => p.media_category === 'xray').map(p => p.id))
    expect(loadMoreButton(wrapper).exists()).toBe(false)

    // Back to "All": page 1 again, and "Load more" asks for page 2, not 3.
    const all = wrapper.findAll('button').find(b => b.text() === 'photoGallery.cat.all')
    await all!.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[data-testid="photo-card"]')).toHaveLength(60)
    await loadMoreButton(wrapper).trigger('click')
    await flushPromises()
    expect(pagesRequested().slice(3)).toEqual(['all:1', 'all:2'])
  })

  it('a pairing re-reads every loaded page instead of dropping back to 60', async () => {
    const wrapper = await mountGallery()
    await loadMoreButton(wrapper).trigger('click')
    await flushPromises()

    // The backend now reports the oldest photo paired with the newest.
    ALL[69]!.paired_document_id = 'ph-00'
    ALL[0]!.paired_document_id = 'ph-69'
    wrapper.findComponent(LightboxStub).vm.$emit('pair-changed')
    await flushPromises()

    expect(pagesRequested().slice(2)).toEqual(['all:1', 'all:2'])
    expect(lightboxDocs.value).toHaveLength(70)
    expect(lightboxDocs.value.find(p => p.id === 'ph-69')?.paired_document_id).toBe('ph-00')
    expect(lightboxDocs.value.find(p => p.id === 'ph-00')?.paired_document_id).toBe('ph-69')
  })
})
