import type { Treatment } from '~~/app/types'
import { DIAGNOSTIC_CATEGORIES, getCategoryForTreatment } from '~~/app/config/odontogramConstants'

/**
 * Findings (caries, fracture, missing tooth...) versus treatments (fillings, crowns...).
 * The catalog decides (`is_diagnostic` of the item the treatment came from); a treatment
 * without a catalog item falls back to the built-in category of its clinical type.
 */
export function useTreatmentKind() {
  const catalog = useTreatmentCatalog()

  function isFinding(treatment: Pick<Treatment, 'clinical_type' | 'catalog_item_id'>): boolean {
    if (treatment.catalog_item_id) {
      const item = catalog.treatments.value.find(row => row.id === treatment.catalog_item_id)
      if (item) return !!item.is_diagnostic
    }
    if (catalog.treatmentIsDiagnostic(treatment.clinical_type)) return true
    const category = getCategoryForTreatment(treatment.clinical_type)
    return category != null && DIAGNOSTIC_CATEGORIES.includes(category)
  }

  return { isFinding }
}
