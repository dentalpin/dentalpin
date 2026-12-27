// Nuxt layer for the `clinical_notes` module.
//
// Components live under ./components with no folder-prefix naming so
// they auto-resolve across layers (e.g. <NoteCard /> from
// PlanDetailView in the treatment_plan layer). The i18n block makes
// @nuxtjs/i18n merge our `clinicalNotes.*` keys into the host es/en.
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
