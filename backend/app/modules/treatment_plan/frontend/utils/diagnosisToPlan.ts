import type {
  ClinicalType,
  OdontogramTreatment,
  PlannedTreatmentItem,
  Surface,
  Treatment,
  TreatmentCreate
} from '~~/app/types'
import {
  TREATMENT_CATEGORIES,
  THERAPEUTIC_CATEGORIES,
  getCategoryForTreatment,
  isSurfaceTreatment,
  normalizeTreatmentType,
  type TreatmentClinicalCategory
} from '~~/app/config/odontogramConstants'

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/**
 * Default ordered therapeutic clinical_type suggestions per diagnostic
 * clinical_type. The first entry is used as the initial editable suggestion;
 * clinicians can always switch to any therapeutic treatment before confirming.
 */
export const DIAGNOSIS_TREATMENT_SUGGESTIONS: Record<string, readonly string[]> = {
  caries: ['filling_composite', 'inlay', 'root_canal_full', 'crown', 'extraction'],
  incipient_caries: ['sealant', 'filling_composite'],
  pigmentation: ['filling_composite', 'veneer'],
  pulpitis: ['root_canal_full', 'extraction'],
  fracture: ['filling_composite', 'crown', 'overlay', 'extraction'],
  missing: ['implant'],
  periapical_small: ['root_canal_full', 'apicoectomy', 'extraction'],
  periapical_medium: ['root_canal_full', 'apicoectomy', 'extraction'],
  periapical_large: ['root_canal_full', 'apicoectomy', 'extraction'],
  rotated: ['bracket', 'attachment'],
  displaced: ['bracket', 'attachment'],
  unerupted: ['extraction']
}

/**
 * Diagnostic types that are pre-checked by default in the batch conversion
 * checklist when creating a new draft plan. Ambiguous or observational
 * findings (incipient caries, pigmentation, missing teeth, malpositions,
 * unerupted teeth) start unchecked so the clinician opts in explicitly.
 */
export const DEFAULT_CHECKED_DIAGNOSES = new Set<string>([
  'caries',
  'pulpitis',
  'fracture',
  'periapical_small',
  'periapical_medium',
  'periapical_large'
])

export interface DiagnosisEntry {
  /** Stable per-tooth key (`${treatmentId}:${toothNumber}`). */
  key: string
  treatmentId: string
  clinicalType: ClinicalType
  toothNumber: number
  surfaces: Surface[]
  catalogItem?: Treatment['catalog_item']
}

export interface TherapeuticOption {
  /** Unique option value (catalog item UUID when backed by catalog, else clinical_type). */
  value: string
  label: string
  clinicalType: string
  catalogItemId: string | null
  suggested: boolean
}

export function isDiagnosticClinicalType(clinicalType: string | null | undefined): boolean {
  if (!clinicalType) return false
  return getCategoryForTreatment(clinicalType) === 'diagnostico'
}

export function isDefaultCheckedDiagnosis(clinicalType: string): boolean {
  return DEFAULT_CHECKED_DIAGNOSES.has(normalizeTreatmentType(clinicalType))
}

function surfacesOverlap(a: readonly string[], b: readonly string[]): boolean {
  if (a.length === 0 || b.length === 0) return true
  return a.some(surface => b.includes(surface))
}

function isDiagnosticCoveredByCandidate(
  entry: DiagnosisEntry,
  candidateType: string,
  candidateTooth: number,
  candidateSurfaces: readonly string[]
): boolean {
  if (candidateTooth !== entry.toothNumber) return false
  if (isDiagnosticClinicalType(candidateType)) return false

  // A whole-tooth therapeutic treatment (crown, root canal, extraction,
  // implant...) covers any finding on that tooth.
  if (!isSurfaceTreatment(candidateType)) return true

  // Surface-to-surface: require at least one shared surface when both carry
  // surface lists, so caries on M is not hidden by a filling on D.
  return surfacesOverlap(entry.surfaces, candidateSurfaces)
}

/**
 * Return patient diagnostic findings (`status === 'existing'`, diagnostic
 * clinical_type, non-migrated) that are not yet covered by any planned
 * therapeutic treatment on the chart or any active/pending/completed item in
 * the provided plan items.
 */
export function findUncoveredDiagnoses(
  treatments: readonly Treatment[],
  planItems: readonly PlannedTreatmentItem[] = []
): DiagnosisEntry[] {
  const diagnosticEntries: DiagnosisEntry[] = []

  for (const treatment of treatments) {
    if (treatment.status !== 'existing') continue
    if (treatment.source_module === 'migration_import') continue
    if (!isDiagnosticClinicalType(treatment.clinical_type)) continue

    for (const tooth of treatment.teeth ?? []) {
      diagnosticEntries.push({
        key: `${treatment.id}:${tooth.tooth_number}`,
        treatmentId: treatment.id,
        clinicalType: normalizeTreatmentType(treatment.clinical_type) as ClinicalType,
        toothNumber: tooth.tooth_number,
        surfaces: (tooth.surfaces ?? []) as Surface[],
        catalogItem: treatment.catalog_item
      })
    }
  }

  const plannedChartTreatments = treatments.filter(
    t => t.status === 'planned' && !isDiagnosticClinicalType(t.clinical_type)
  )

  const livePlanItems = planItems.filter(
    item => item.status !== 'cancelled' && item.treatment
  )

  return diagnosticEntries
    .filter((entry) => {
      const coveredByChart = plannedChartTreatments.some(t =>
        (t.teeth ?? []).some(tooth =>
          isDiagnosticCoveredByCandidate(
            entry,
            t.clinical_type,
            tooth.tooth_number,
            tooth.surfaces ?? []
          )
        )
      )
      if (coveredByChart) return false

      const coveredByPlan = livePlanItems.some(item =>
        (item.treatment?.teeth ?? []).some(tooth =>
          isDiagnosticCoveredByCandidate(
            entry,
            item.treatment!.clinical_type,
            tooth.tooth_number,
            tooth.surfaces ?? []
          )
        )
      )
      return !coveredByPlan
    })
    .sort((a, b) => a.toothNumber - b.toothNumber || a.clinicalType.localeCompare(b.clinicalType))
}

function localizedCatalogName(
  item: OdontogramTreatment,
  locale: string
): string {
  return item.names?.[locale] || item.names?.es || item.names?.en || item.internal_code
}

export type CatalogTherapeuticItem = OdontogramTreatment & {
  sort_order?: number | null
}

/**
 * Preferred seed-catalog `internal_code` for `root_canal_full` based on FDI
 * tooth notation:
 * - Deciduous teeth (`51–55`, `61–65`, `71–75`, `81–85`) -> `ENDO-PED`
 * - Permanent incisors/canines (`x1–x3`) and lower premolars (`34, 35, 44, 45`) -> `ENDO-UNI`
 * - Upper premolars (`14, 15, 24, 25`) -> `ENDO-BI`
 * - Permanent molars (`x6–x8`) -> `ENDO-MULTI`
 *
 * Returns `null` when `toothNumber` is missing or outside standard FDI ranges.
 */
export function getPreferredRootCanalCode(toothNumber?: number | null): string | null {
  if (typeof toothNumber !== 'number' || !Number.isInteger(toothNumber)) return null
  const quadrant = Math.floor(toothNumber / 10)
  const position = toothNumber % 10

  if (quadrant >= 5 && quadrant <= 8 && position >= 1 && position <= 5) {
    return 'ENDO-PED'
  }

  if (quadrant >= 1 && quadrant <= 4 && position >= 1 && position <= 8) {
    if (position >= 1 && position <= 3) return 'ENDO-UNI'
    if (position === 4 || position === 5) {
      return quadrant <= 2 ? 'ENDO-BI' : 'ENDO-UNI'
    }
    if (position >= 6 && position <= 8) return 'ENDO-MULTI'
  }

  return null
}

/**
 * Returns `true` when the top suggested treatment for `diagnosisType` is
 * `root_canal_full`, the clinic catalog exposes multiple single-tooth
 * `root_canal_full` items, and none matches the FDI tooth-preferred seed code.
 * In that case the batch checklist keeps the row unchecked so the clinician
 * selects the intended endodontic item explicitly.
 */
export function hasAmbiguousRootCanalTie(
  catalogTreatments: readonly CatalogTherapeuticItem[],
  diagnosisType: string,
  toothNumber?: number | null
): boolean {
  const normalizedDiag = normalizeTreatmentType(diagnosisType)
  const suggestedOrder = DIAGNOSIS_TREATMENT_SUGGESTIONS[normalizedDiag] ?? ['filling_composite']
  if (suggestedOrder[0] !== 'root_canal_full') return false

  const rootCanalItems = catalogTreatments.filter((item) => {
    if (item.is_diagnostic) return false
    if (item.treatment_scope && item.treatment_scope !== 'tooth') return false
    if (!item.odontogram_treatment_type) return false
    return normalizeTreatmentType(item.odontogram_treatment_type) === 'root_canal_full'
  })

  if (rootCanalItems.length <= 1) return false

  const preferredCode = getPreferredRootCanalCode(toothNumber)?.toLowerCase() ?? null
  if (!preferredCode) return true

  return !rootCanalItems.some(item => (item.internal_code ?? '').toLowerCase() === preferredCode)
}

/**
 * Build selectable single-tooth therapeutic options for a given diagnostic
 * clinical_type, placing suggested clinical mappings first.
 *
 * Within the same suggestion rank, ties are broken by:
 * 1. FDI tooth-preferred endodontic seed code (`ENDO-UNI`/`ENDO-BI`/
 *    `ENDO-MULTI`/`ENDO-PED`) for `root_canal_full` when present in catalog.
 * 2. Exact match on `internal_code` or raw `odontogram_treatment_type` against
 *    the suggested clinical type.
 * 3. Catalog order (`sort_order` when present, otherwise catalog array order).
 * 4. Localized display name (`localeCompare`).
 */
export function buildTherapeuticOptions(
  catalogTreatments: readonly CatalogTherapeuticItem[],
  diagnosisType: string,
  locale: string,
  translate: (key: string) => string,
  toothNumber?: number | null
): TherapeuticOption[] {
  const normalizedDiag = normalizeTreatmentType(diagnosisType)
  const suggestedOrder = DIAGNOSIS_TREATMENT_SUGGESTIONS[normalizedDiag] ?? ['filling_composite']
  const suggestedRank = new Map<string, number>(
    suggestedOrder.map((type, idx) => [type, idx])
  )
  const preferredRootCanalCode = getPreferredRootCanalCode(toothNumber)?.toLowerCase() ?? null

  interface RankedOption {
    option: TherapeuticOption
    toothCodeMatch: boolean
    exactCodeMatch: boolean
    exactTypeMatch: boolean
    sortOrder: number | null
    catalogIndex: number
  }

  const ranked: RankedOption[] = []
  const seenValues = new Set<string>()

  // 1. Prefer real catalog items mapped to single-tooth therapeutic odontogram types.
  const therapeuticCatalogItems = catalogTreatments.filter((item) => {
    if (item.is_diagnostic) return false
    if (item.treatment_scope && item.treatment_scope !== 'tooth') return false
    const oType = item.odontogram_treatment_type
    if (!oType) return false
    const cat = getCategoryForTreatment(oType)
    return cat !== null && THERAPEUTIC_CATEGORIES.includes(cat as TreatmentClinicalCategory)
  })

  therapeuticCatalogItems.forEach((item, catalogIndex) => {
    const rawType = item.odontogram_treatment_type!
    const clinicalType = normalizeTreatmentType(rawType)
    const value = item.id
    if (seenValues.has(value)) return
    seenValues.add(value)
    const target = clinicalType.toLowerCase()
    const code = (item.internal_code ?? '').toLowerCase()
    ranked.push({
      option: {
        value,
        label: localizedCatalogName(item, locale),
        clinicalType,
        catalogItemId: UUID_RE.test(item.id) ? item.id : null,
        suggested: suggestedRank.has(clinicalType)
      },
      toothCodeMatch: clinicalType === 'root_canal_full' && preferredRootCanalCode !== null && code === preferredRootCanalCode,
      exactCodeMatch: code === target,
      exactTypeMatch: rawType.toLowerCase() === target,
      sortOrder: typeof item.sort_order === 'number' ? item.sort_order : null,
      catalogIndex
    })
  })

  // 2. Fallback to standard therapeutic constants when catalog is empty or missing a type.
  if (ranked.length === 0) {
    let fallbackIndex = 0
    for (const category of TREATMENT_CATEGORIES) {
      if (!THERAPEUTIC_CATEGORIES.includes(category.key)) continue
      for (const clinicalType of category.treatments) {
        if (seenValues.has(clinicalType)) continue
        seenValues.add(clinicalType)
        const key = `odontogram.treatments.types.${clinicalType}`
        const translated = translate(key)
        ranked.push({
          option: {
            value: clinicalType,
            label: translated !== key ? translated : clinicalType,
            clinicalType,
            catalogItemId: null,
            suggested: suggestedRank.has(clinicalType)
          },
          toothCodeMatch: false,
          exactCodeMatch: true,
          exactTypeMatch: true,
          sortOrder: null,
          catalogIndex: fallbackIndex++
        })
      }
    }
  }

  return ranked
    .sort((a, b) => {
      const rankA = suggestedRank.get(a.option.clinicalType) ?? Number.MAX_SAFE_INTEGER
      const rankB = suggestedRank.get(b.option.clinicalType) ?? Number.MAX_SAFE_INTEGER
      if (rankA !== rankB) return rankA - rankB

      if (a.toothCodeMatch !== b.toothCodeMatch) return a.toothCodeMatch ? -1 : 1
      if (a.exactCodeMatch !== b.exactCodeMatch) return a.exactCodeMatch ? -1 : 1
      if (a.exactTypeMatch !== b.exactTypeMatch) return a.exactTypeMatch ? -1 : 1

      const hasOrderA = a.sortOrder !== null
      const hasOrderB = b.sortOrder !== null
      if (hasOrderA && hasOrderB) {
        if (a.sortOrder! !== b.sortOrder!) return a.sortOrder! - b.sortOrder!
      } else if (hasOrderA !== hasOrderB) {
        return hasOrderA ? -1 : 1
      } else if (a.catalogIndex !== b.catalogIndex) {
        return a.catalogIndex - b.catalogIndex
      }

      return a.option.label.localeCompare(b.option.label)
    })
    .map(entry => entry.option)
}

export function pickDefaultTherapeuticOption(
  options: readonly TherapeuticOption[]
): TherapeuticOption | null {
  return options[0] ?? null
}

/**
 * Build the `POST /odontogram/patients/{id}/treatments` payload for a
 * single-tooth planned treatment derived from a diagnosis entry, inheriting
 * surfaces only when the chosen therapeutic treatment is surface-based.
 */
export function buildPlannedTreatmentPayload(
  toothNumber: number,
  surfaces: readonly Surface[],
  option: TherapeuticOption
): TreatmentCreate {
  const payload: TreatmentCreate = {
    clinical_type: option.clinicalType as ClinicalType,
    tooth_numbers: [toothNumber],
    status: 'planned',
    source_module: 'treatment_plan'
  }
  if (option.catalogItemId) {
    payload.catalog_item_id = option.catalogItemId
  }
  if (isSurfaceTreatment(option.clinicalType) && surfaces.length > 0) {
    payload.surfaces = [...surfaces]
  }
  return payload
}
