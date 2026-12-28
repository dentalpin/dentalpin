import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import PhotoCard from '../../module_layers/media/frontend/components/media/PhotoCard.vue'
import PhotoLightbox from '../../module_layers/media/frontend/components/media/PhotoLightbox.vue'

// #1762: the gallery card overlay, the lightbox badges and the pair picker
// printed the stored taxonomy codes ("photo", "intraoral", "lateral_left")
// instead of the photoGallery.kind/cat/sub labels the upload dialog uses.

mockNuxtImport('useApi', () => () => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  del: vi.fn(),
  raw: vi.fn(async () => ({ ok: false }))
}))

// The pair picker opens from "Pair", which needs media.documents.write (#1901).
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

// CI registers no module layers, so `usePhotos` and `PhotoCard` are not
// auto-imported there: hand the lightbox stand-ins both ways.
vi.stubGlobal('usePhotos', () => ({ pairPhotos: vi.fn(), unpair: vi.fn() }))
afterAll(() => vi.unstubAllGlobals())
const CardStub = defineComponent({ name: 'PhotoCard', setup: () => () => h('div') })
const comps = { PhotoCard: CardStub }

const base = {
  patient_id: 'p1',
  mime_type: 'image/jpeg',
  document_type: 'other',
  created_at: '2026-12-01T10:00:00Z',
  captured_at: '2026-12-01T10:00:00Z',
  paired_document_id: null,
  tags: []
}
const lateral = { ...base, id: 'd1', title: 'Img 1', media_kind: 'photo', media_category: 'intraoral', media_subtype: 'lateral_left' }
const ceph = { ...base, id: 'd2', title: 'Img 2', media_kind: 'xray', media_category: 'xray', media_subtype: 'cephalometric_lateral' }
const extraoral = { ...base, id: 'd3', title: 'Img 3', media_kind: 'photo', media_category: 'extraoral', media_subtype: null }

function bodyText() {
  return document.body.textContent?.replace(/\s+/g, ' ') ?? ''
}

const cases = [
  { locale: 'en', kind: 'Photo', cat: 'Intraoral', sub: 'Left lateral', ceph: 'Ceph lateral', extra: 'Extraoral', pair: 'Pair before/after' },
  { locale: 'es', kind: 'Foto', cat: 'Intraoral', sub: 'Lateral izda', ceph: 'Cefalo lateral', extra: 'Extraoral', pair: 'Emparejar antes/después' },
  // pt-BR has no photoGallery keys of its own: they come from pt.
  { locale: 'pt-BR', kind: 'Foto', cat: 'Intraoral', sub: 'Lateral esquerda', ceph: null, extra: null, pair: null }
]

describe('media taxonomy labels', () => {
  afterEach(async () => {
    document.body.innerHTML = ''
    await useNuxtApp().$i18n.setLocale('en')
  })

  for (const c of cases) {
    it(`PhotoCard overlay shows the subtype label [${c.locale}]`, async () => {
      await useNuxtApp().$i18n.setLocale(c.locale)
      const expected = useNuxtApp().$i18n.t('photoGallery.sub.lateral_left')
      expect(expected).not.toBe('photoGallery.sub.lateral_left')
      const card = await mountSuspended(PhotoCard, { props: { document: lateral as never } })
      expect(card.text()).toContain(expected)
      expect(card.text()).not.toContain('lateral_left')
      if (c.sub) expect(expected).toBe(c.sub)
    })

    it(`PhotoLightbox badges show kind, category and subtype labels [${c.locale}]`, async () => {
      await useNuxtApp().$i18n.setLocale(c.locale)
      const lb = await mountSuspended(PhotoLightbox, {
        props: { open: true, documents: [lateral] as never, startId: 'd1' },
        global: { components: comps, stubs: comps }
      })
      await flushPromises()
      const text = bodyText()
      expect(text).toContain(c.kind)
      expect(text).toContain(c.cat)
      if (c.sub) expect(text).toContain(c.sub)
      expect(text).not.toMatch(/\bphoto\b/)
      expect(text).not.toMatch(/\bintraoral\b/)
      expect(text).not.toContain('lateral_left')
      lb.unmount()
    })
  }

  for (const c of cases.filter(x => x.pair)) {
    it(`pair picker labels candidates by subtype, else category [${c.locale}]`, async () => {
      await useNuxtApp().$i18n.setLocale(c.locale)
      const lb = await mountSuspended(PhotoLightbox, {
        props: { open: true, documents: [lateral, ceph, extraoral] as never, startId: 'd1', enablePairing: true },
        global: { components: comps, stubs: comps }
      })
      await flushPromises()
      const pairBtn = Array.from(document.body.querySelectorAll('button')).find(b => b.textContent?.includes(c.pair!))
      expect(pairBtn).toBeTruthy()
      pairBtn!.click()
      await flushPromises()
      const text = bodyText()
      expect(text).toContain(c.ceph!)
      expect(text).toContain(c.extra!)
      expect(text).not.toContain('cephalometric_lateral')
      expect(text).not.toMatch(/\bextraoral\b/)
      lb.unmount()
    })
  }
})
