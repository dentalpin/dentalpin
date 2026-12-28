// Nuxt layer for the `india_gst` module (India GST compliance).
//
// Components auto-import with no folder prefix to match other layers.
// i18n keys are namespaced under `indiaGst.*` so they don't collide
// with host or other modules.
export default defineNuxtConfig({
  components: [
    { path: './components', pathPrefix: false }
  ],
  i18n: {
    locales: [
      { code: 'en', file: 'en.json' },
      { code: 'es', file: 'es.json' },
      { code: 'fr', file: 'fr.json' },
      { code: 'pt', file: 'pt.json' },
      { code: 'ta', file: 'ta.json' },
      { code: 'te', file: 'te.json' },
      { code: 'hi', file: 'hi.json' },
      { code: 'de', file: 'de.json' },
      { code: 'pl', file: 'pl.json' },
      { code: 'it', file: 'it.json' },
      { code: 'hu', file: 'hu.json' },
      { code: 'ar', file: 'ar.json' },
      { code: 'fa', file: 'fa.json' }
    ],
    langDir: 'locales'
  }
})
