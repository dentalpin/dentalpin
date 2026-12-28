import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import PhotoLightbox from '../../module_layers/media/frontend/components/media/PhotoLightbox.vue'

// #1901: the lightbox showed "Pair" and "Unpair" to roles without
// media.documents.write (e.g. hygienist), and the server answered 403.
// Those buttons now need the write permission; "Compare" on an existing
// pair stays for readers.

mockNuxtImport('useApi', () => () => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  del: vi.fn(),
  raw: vi.fn(async () => ({ ok: false }))
}))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))

const granted = new Set<string>()
mockNuxtImport('usePermissions', () => () => ({ can: (p: string) => granted.has(p) }))

// CI registers no module layers, so `usePhotos` and `PhotoCard` are not
// auto-imported there: hand the lightbox stand-ins both ways.
vi.stubGlobal('usePhotos', () => ({ pairPhotos: vi.fn(), unpair: vi.fn() }))
afterAll(() => vi.unstubAllGlobals())
const CardStub = defineComponent({ name: 'PhotoCard', setup: () => () => h('div') })
const comps = { PhotoCard: CardStub }

const photo = (id: string, paired: string | null) => ({
  id,
  title: id,
  patient_id: 'p1',
  media_kind: 'photo',
  media_category: 'intraoral',
  media_subtype: null,
  paired_document_id: paired,
  mime_type: 'image/jpeg',
  tags: [],
  created_at: '2026-01-01T00:00:00Z'
})

async function buttonsFor(docs: ReturnType<typeof photo>[]) {
  const w = await mountSuspended(PhotoLightbox, {
    props: { open: true, documents: docs as never, startId: 'a', enablePairing: true },
    global: { components: comps, stubs: comps },
    attachTo: document.body
  })
  await flushPromises()
  const labels = Array.from(document.body.querySelectorAll('button'))
    .map(b => b.textContent?.trim() ?? '')
  w.unmount()
  return labels
}

afterEach(() => {
  granted.clear()
  document.body.innerHTML = ''
})

describe('PhotoLightbox pair controls follow media.documents.write', () => {
  it('a reader gets no Pair button on an unpaired photo', async () => {
    granted.add('media.documents.read')
    const labels = await buttonsFor([photo('a', null), photo('b', null)])
    expect(labels).not.toContain('photoGallery.pair.pair')
  })

  it('a reader can compare a pair but not unpair it', async () => {
    granted.add('media.documents.read')
    const labels = await buttonsFor([photo('a', 'b'), photo('b', 'a')])
    expect(labels).toContain('photoGallery.pair.compare')
    expect(labels).not.toContain('photoGallery.pair.unpair')
  })

  it('a writer gets Pair, Compare and Unpair', async () => {
    granted.add('media.documents.read')
    granted.add('media.documents.write')
    expect(await buttonsFor([photo('a', null), photo('b', null)])).toContain('photoGallery.pair.pair')
    const paired = await buttonsFor([photo('a', 'b'), photo('b', 'a')])
    expect(paired).toContain('photoGallery.pair.compare')
    expect(paired).toContain('photoGallery.pair.unpair')
  })
})
