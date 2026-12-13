// Nuxt layer for the `agenda` module.
//
// Components live under ./components with no folder-prefix naming
// (matches host convention so <PatientQuickInfo /> and friends resolve
// across layers).
export default defineNuxtConfig({
  components: [
    { path: './components', pathPrefix: false }
  ],
  i18n: {
    locales: [
      { code: 'en', file: 'agenda-en.json' },
      { code: 'es', file: 'agenda-es.json' }
    ],
    langDir: 'locales'
  }
})
