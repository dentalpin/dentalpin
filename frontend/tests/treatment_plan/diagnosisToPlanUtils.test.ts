// @vitest-environment happy-dom
import { describe, expect, it } from 'vitest'
import type { OdontogramTreatment, PlannedTreatmentItem, Treatment } from '../../app/types'
import {
  buildPlannedTreatmentPayload,
  buildTherapeuticOptions,
  findUncoveredDiagnoses,
  getPreferredRootCanalCode,
  hasAmbiguousRootCanalTie,
  isDefaultCheckedDiagnosis,
  isDiagnosticClinicalType,
  pickDefaultTherapeuticOption
} from '#module-layers/treatment_plan/frontend/utils/diagnosisToPlan'

function makeTreatment(overrides: Partial<Treatment> & { id: string, clinical_type: string }): Treatment {
  return {
    clinic_id: 'clinic-1',
    patient_id: 'patient-1',
    scope: 'tooth',
    status: 'existing',
    recorded_at: '2026-12-20T10:00:00Z',
    source_module: 'odontogram',
    teeth: [{ tooth_number: 16, surfaces: ['M', 'O'] }],
    ...overrides
  } as Treatment
}

describe('diagnosisToPlan pure helpers (#1777)', () => {
  it('identifies diagnostic vs therapeutic clinical types and default-checked findings', () => {
    expect(isDiagnosticClinicalType('caries')).toBe(true)
    expect(isDiagnosticClinicalType('pulpitis')).toBe(true)
    expect(isDiagnosticClinicalType('missing')).toBe(true)
    expect(isDiagnosticClinicalType('filling_composite')).toBe(false)
    expect(isDiagnosticClinicalType('crown')).toBe(false)

    expect(isDefaultCheckedDiagnosis('caries')).toBe(true)
    expect(isDefaultCheckedDiagnosis('pulpitis')).toBe(true)
    expect(isDefaultCheckedDiagnosis('missing')).toBe(false)
    expect(isDefaultCheckedDiagnosis('incipient_caries')).toBe(false)
  })

  it('finds uncovered diagnoses and respects surface overlap, whole-tooth coverage, and cancelled items', () => {
    const treatments: Treatment[] = [
      // Uncovered caries on 16 (M, O)
      makeTreatment({ id: 't-1', clinical_type: 'caries', teeth: [{ tooth_number: 16, surfaces: ['M', 'O'] }] }),
      // Caries on 25 (D) — NOT covered by a planned filling on 25 (M)
      makeTreatment({ id: 't-2', clinical_type: 'caries', teeth: [{ tooth_number: 25, surfaces: ['D'] }] }),
      makeTreatment({ id: 't-2-plan', clinical_type: 'filling_composite', status: 'planned', teeth: [{ tooth_number: 25, surfaces: ['M'] }] }),
      // Caries on 36 (O) — covered by planned crown on 36 (whole-tooth)
      makeTreatment({ id: 't-3', clinical_type: 'caries', teeth: [{ tooth_number: 36, surfaces: ['O'] }] }),
      makeTreatment({ id: 't-3-plan', clinical_type: 'crown', status: 'planned', teeth: [{ tooth_number: 36, surfaces: [] }] }),
      // Existing restoration (not diagnostic) — must be ignored
      makeTreatment({ id: 't-4', clinical_type: 'crown', status: 'existing', teeth: [{ tooth_number: 11, surfaces: [] }] }),
      // Migrated historical finding — must be ignored
      makeTreatment({ id: 't-5', clinical_type: 'caries', source_module: 'migration_import', teeth: [{ tooth_number: 46, surfaces: ['O'] }] }),
      // Pulpitis on 47 — covered only by a CANCELLED plan item, so still uncovered
      makeTreatment({ id: 't-6', clinical_type: 'pulpitis', teeth: [{ tooth_number: 47, surfaces: [] }] })
    ]

    const planItems = [
      {
        id: 'item-cancelled',
        status: 'cancelled',
        treatment: makeTreatment({ id: 't-6-old', clinical_type: 'root_canal_full', status: 'planned', teeth: [{ tooth_number: 47, surfaces: [] }] })
      }
    ] as unknown as PlannedTreatmentItem[]

    const uncovered = findUncoveredDiagnoses(treatments, planItems)
    expect(uncovered.map(u => `${u.toothNumber}:${u.clinicalType}`)).toEqual([
      '16:caries',
      '25:caries',
      '47:pulpitis'
    ])
  })

  it('treats subsequent performed therapeutic treatments as covering, but not earlier restorations (secondary caries)', () => {
    const treatments: Treatment[] = [
      // Tooth 16: caries diagnosed on Dec 10, filling performed AFTER on Dec 15 -> covered
      makeTreatment({
        id: 'diag-16',
        clinical_type: 'caries',
        status: 'existing',
        recorded_at: '2026-12-10T10:00:00Z',
        performed_at: '2026-12-10T10:00:00Z',
        teeth: [{ tooth_number: 16, surfaces: ['O'] }]
      }),
      makeTreatment({
        id: 'tx-16-after',
        clinical_type: 'filling_composite',
        status: 'existing',
        recorded_at: '2026-12-08T10:00:00Z',
        performed_at: '2026-12-15T10:00:00Z',
        teeth: [{ tooth_number: 16, surfaces: ['O'] }]
      }),

      // Tooth 26: old filling performed on Jan 10, secondary caries diagnosed AFTER on Dec 10 -> NOT covered
      makeTreatment({
        id: 'tx-26-old',
        clinical_type: 'filling_composite',
        status: 'existing',
        recorded_at: '2026-01-10T09:00:00Z',
        performed_at: '2026-01-10T09:00:00Z',
        teeth: [{ tooth_number: 26, surfaces: ['O'] }]
      }),
      makeTreatment({
        id: 'diag-26-secondary',
        clinical_type: 'caries',
        status: 'existing',
        recorded_at: '2026-12-10T10:00:00Z',
        performed_at: '2026-12-10T10:00:00Z',
        teeth: [{ tooth_number: 26, surfaces: ['O'] }]
      }),

      // Tooth 36: caries on O diagnosed on Dec 10, extraction performed AFTER on Dec 12 -> covered (whole tooth)
      makeTreatment({
        id: 'diag-36',
        clinical_type: 'caries',
        status: 'existing',
        recorded_at: '2026-12-10T10:00:00Z',
        teeth: [{ tooth_number: 36, surfaces: ['O'] }]
      }),
      makeTreatment({
        id: 'tx-36-extract',
        clinical_type: 'extraction',
        status: 'existing',
        recorded_at: '2026-12-12T11:00:00Z',
        performed_at: '2026-12-12T11:00:00Z',
        teeth: [{ tooth_number: 36, surfaces: [] }]
      })
    ]

    const uncovered = findUncoveredDiagnoses(treatments)
    expect(uncovered.map(u => `${u.toothNumber}:${u.clinicalType}`)).toEqual([
      '26:caries'
    ])
  })

  it('requires every diagnosed surface to be covered and unions surfaces across multiple treatments', () => {
    const cariesMO = makeTreatment({
      id: 'diag-16-mo',
      clinical_type: 'caries',
      recorded_at: '2026-12-10T10:00:00Z',
      teeth: [{ tooth_number: 16, surfaces: ['M', 'O'] }]
    })
    const plannedO = makeTreatment({
      id: 'tx-16-o',
      clinical_type: 'filling_composite',
      status: 'planned',
      teeth: [{ tooth_number: 16, surfaces: ['O'] }]
    })
    const plannedM = makeTreatment({
      id: 'tx-16-m',
      clinical_type: 'filling_composite',
      status: 'planned',
      teeth: [{ tooth_number: 16, surfaces: ['M'] }]
    })
    const oldPerformedM = makeTreatment({
      id: 'tx-16-m-old',
      clinical_type: 'filling_composite',
      status: 'existing',
      recorded_at: '2026-01-01T10:00:00Z',
      performed_at: '2026-01-01T10:00:00Z',
      teeth: [{ tooth_number: 16, surfaces: ['M'] }]
    })

    // Only O planned -> M still uncovered
    expect(findUncoveredDiagnoses([cariesMO, plannedO]).map(u => u.toothNumber)).toEqual([16])
    // Old performed M + planned O -> old M does not count, still uncovered
    expect(findUncoveredDiagnoses([cariesMO, plannedO, oldPerformedM]).map(u => u.toothNumber)).toEqual([16])
    // Planned O + planned M -> union covers both M and O
    expect(findUncoveredDiagnoses([cariesMO, plannedO, plannedM])).toEqual([])
  })

  it('orders suggested catalog treatments first and falls back to constants when catalog is empty', () => {
    const catalog: OdontogramTreatment[] = [
      {
        id: '11111111-1111-1111-1111-111111111111',
        internal_code: 'EXT',
        names: { es: 'Extracción', en: 'Extraction' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'extraction'
      } as OdontogramTreatment,
      {
        id: '22222222-2222-2222-2222-222222222222',
        internal_code: 'COMP',
        names: { es: 'Composite', en: 'Composite filling' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'filling_composite'
      } as OdontogramTreatment
    ]

    const options = buildTherapeuticOptions(catalog, 'caries', 'en', k => k)
    const def = pickDefaultTherapeuticOption(options)
    expect(def?.clinicalType).toBe('filling_composite')
    expect(def?.catalogItemId).toBe('22222222-2222-2222-2222-222222222222')
    expect(def?.label).toBe('Composite filling')

    const fallbackOptions = buildTherapeuticOptions([], 'pulpitis', 'en', k => k)
    expect(pickDefaultTherapeuticOption(fallbackOptions)?.clinicalType).toBe('root_canal_full')
    expect(pickDefaultTherapeuticOption(fallbackOptions)?.catalogItemId).toBeNull()
  })

  it('prefers exact internal_code/type match, then sort_order, then name so pulpitis suggests Endodoncia over Apicoformación', () => {
    // 1. Catalog with sort_order: Apicoformación comes first alphabetically and in array,
    //    but Endodoncia has a lower sort_order and must win.
    const catalogBySortOrder = [
      {
        id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
        internal_code: 'ENDO-APICOFORM',
        names: { es: 'Apicoformación', en: 'Apexification' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 50
      },
      {
        id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
        internal_code: 'ENDO-UNI',
        names: { es: 'Endodoncia', en: 'Root canal' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 10
      }
    ] as unknown as OdontogramTreatment[]

    const bySortOrder = buildTherapeuticOptions(catalogBySortOrder, 'pulpitis', 'es', k => k)
    expect(pickDefaultTherapeuticOption(bySortOrder)?.label).toBe('Endodoncia')
    expect(bySortOrder.map(o => o.label)).toEqual(['Endodoncia', 'Apicoformación'])

    // 2. Exact internal_code match beats sort_order and name.
    const catalogByExactCode = [
      {
        id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
        internal_code: 'ENDO-APICOFORM',
        names: { es: 'Apicoformación', en: 'Apexification' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 1
      },
      {
        id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
        internal_code: 'root_canal_full',
        names: { es: 'Endodoncia', en: 'Root canal' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 99
      }
    ] as unknown as OdontogramTreatment[]

    const byExactCode = buildTherapeuticOptions(catalogByExactCode, 'pulpitis', 'es', k => k)
    expect(pickDefaultTherapeuticOption(byExactCode)?.label).toBe('Endodoncia')

    // 3. Same sort_order falls back to localized name.
    const catalogTie = [
      {
        id: 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
        internal_code: 'ENDO-UNI',
        names: { es: 'Endodoncia unirradicular' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 10
      },
      {
        id: 'cccccccc-cccc-cccc-cccc-cccccccccccc',
        internal_code: 'ENDO-BI',
        names: { es: 'Endodoncia birradicular' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 10
      }
    ] as unknown as OdontogramTreatment[]

    const byName = buildTherapeuticOptions(catalogTie, 'pulpitis', 'es', k => k)
    expect(byName.map(o => o.label)).toEqual([
      'Endodoncia birradicular',
      'Endodoncia unirradicular'
    ])
  })

  it('prefers endodontic catalog item matching FDI tooth type (36->molar, 14->birradicular, 35/13->unirradicular, 55->temporal) and flags ambiguous custom catalogs', () => {
    const seedEndoCatalog = [
      {
        id: '11111111-1111-1111-1111-111111111101',
        internal_code: 'ENDO-UNI',
        names: { es: 'Endodoncia unirradicular' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 10
      },
      {
        id: '11111111-1111-1111-1111-111111111102',
        internal_code: 'ENDO-BI',
        names: { es: 'Endodoncia birradicular' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 20
      },
      {
        id: '11111111-1111-1111-1111-111111111103',
        internal_code: 'ENDO-MULTI',
        names: { es: 'Endodoncia molar' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 30
      },
      {
        id: '11111111-1111-1111-1111-111111111104',
        internal_code: 'ENDO-APICOFORM',
        names: { es: 'Apicoformación' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 40
      },
      {
        id: '11111111-1111-1111-1111-111111111105',
        internal_code: 'ENDO-PED',
        names: { es: 'Endodoncia en pieza temporal' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 50
      }
    ] as unknown as OdontogramTreatment[]

    expect(getPreferredRootCanalCode(36)).toBe('ENDO-MULTI')
    expect(getPreferredRootCanalCode(14)).toBe('ENDO-BI')
    expect(getPreferredRootCanalCode(35)).toBe('ENDO-UNI')
    expect(getPreferredRootCanalCode(13)).toBe('ENDO-UNI')
    expect(getPreferredRootCanalCode(55)).toBe('ENDO-PED')

    expect(pickDefaultTherapeuticOption(buildTherapeuticOptions(seedEndoCatalog, 'pulpitis', 'es', k => k, 36))?.label)
      .toBe('Endodoncia molar')
    expect(pickDefaultTherapeuticOption(buildTherapeuticOptions(seedEndoCatalog, 'pulpitis', 'es', k => k, 14))?.label)
      .toBe('Endodoncia birradicular')
    expect(pickDefaultTherapeuticOption(buildTherapeuticOptions(seedEndoCatalog, 'pulpitis', 'es', k => k, 35))?.label)
      .toBe('Endodoncia unirradicular')
    expect(pickDefaultTherapeuticOption(buildTherapeuticOptions(seedEndoCatalog, 'pulpitis', 'es', k => k, 13))?.label)
      .toBe('Endodoncia unirradicular')
    expect(pickDefaultTherapeuticOption(buildTherapeuticOptions(seedEndoCatalog, 'pulpitis', 'es', k => k, 55))?.label)
      .toBe('Endodoncia en pieza temporal')

    for (const tooth of [36, 14, 35, 13, 55]) {
      expect(hasAmbiguousRootCanalTie(seedEndoCatalog, 'pulpitis', tooth)).toBe(false)
    }

    // Custom clinic catalog without seed ENDO-* codes: falls back to BO order
    // (sort_order -> name) and flags ambiguity when multiple root_canal_full items exist.
    const customEndoCatalog = [
      {
        id: '22222222-2222-2222-2222-222222222201',
        internal_code: 'CLINIC-RC-B',
        names: { es: 'Tratamiento conductos B' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 20
      },
      {
        id: '22222222-2222-2222-2222-222222222202',
        internal_code: 'CLINIC-RC-A',
        names: { es: 'Tratamiento conductos A' },
        is_diagnostic: false,
        treatment_scope: 'tooth',
        odontogram_treatment_type: 'root_canal_full',
        sort_order: 10
      }
    ] as unknown as OdontogramTreatment[]

    const fallback = buildTherapeuticOptions(customEndoCatalog, 'pulpitis', 'es', k => k, 36)
    expect(fallback.map(o => o.label)).toEqual([
      'Tratamiento conductos A',
      'Tratamiento conductos B'
    ])
    expect(hasAmbiguousRootCanalTie(customEndoCatalog, 'pulpitis', 36)).toBe(true)
  })

  it('inherits surfaces only for surface-based therapeutic treatments', () => {
    const surfacePayload = buildPlannedTreatmentPayload(16, ['M', 'O'], {
      value: '22222222-2222-2222-2222-222222222222',
      label: 'Composite',
      clinicalType: 'filling_composite',
      catalogItemId: '22222222-2222-2222-2222-222222222222',
      suggested: true
    })
    expect(surfacePayload).toEqual({
      clinical_type: 'filling_composite',
      catalog_item_id: '22222222-2222-2222-2222-222222222222',
      tooth_numbers: [16],
      surfaces: ['M', 'O'],
      status: 'planned',
      source_module: 'treatment_plan'
    })

    const wholeToothPayload = buildPlannedTreatmentPayload(16, ['M', 'O'], {
      value: 'root_canal_full',
      label: 'Root canal',
      clinicalType: 'root_canal_full',
      catalogItemId: null,
      suggested: true
    })
    expect(wholeToothPayload.surfaces).toBeUndefined()
    expect(wholeToothPayload.status).toBe('planned')
  })
})
