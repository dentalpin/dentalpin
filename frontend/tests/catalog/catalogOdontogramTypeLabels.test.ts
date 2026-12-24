import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { ALL_TREATMENT_TYPES } from '../../app/config/odontogramConstants'
import es from '../../i18n/locales/es.json'

// The catalog item modal labelled its "odontogram display type" options with
// `odontogram.treatments.<type>`, a path that does not exist, so every option
// fell back to the raw key (filling, pulpitis, periapical_medium…). The type
// names live under `odontogram.treatments.types`.

describe('catalog item modal odontogram type labels', () => {
  it('reads the labels from odontogram.treatments.types', () => {
    const source = readFileSync(
      resolve(__dirname, '../../module_layers/catalog/frontend/components/catalog/CatalogItemModal.vue'),
      'utf8'
    )
    expect(source).toContain('`odontogram.treatments.types.${type}`')
  })

  it('has a Spanish label for every treatment type', () => {
    const types = (es as { odontogram: { treatments: { types: Record<string, string> } } })
      .odontogram.treatments.types
    const missing = ALL_TREATMENT_TYPES.filter(type => !types[type])
    expect(missing).toEqual([])
  })
})
