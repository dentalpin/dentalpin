// Nuxt layer for the `whatsapp_evolution` module.
//
// Components auto-resolve with no folder prefix; the i18n block merges our
// `whatsapp_evolution.*` keys into the host locales.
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
      { code: 'de', file: 'de.json' },
      { code: 'it', file: 'it.json' }
    ],
    langDir: 'locales'
  }
})
