import type { PlannedTreatmentItem, Surface } from '~~/app/types'
import {
  buildPlannedTreatmentPayload,
  type DiagnosisEntry,
  type TherapeuticOption
} from '../utils/diagnosisToPlan'

export interface DiagnosisPlanSelection {
  entry: Pick<DiagnosisEntry, 'toothNumber' | 'surfaces'>
  option: TherapeuticOption
}

/**
 * Orchestrates creating a planned odontogram treatment and attaching it to a
 * draft treatment plan using the existing module APIs.
 */
export function useDiagnosisToPlan() {
  const { createTreatment, deleteTreatment } = useTreatments()
  const { addItem } = useTreatmentPlans()

  async function planDiagnosisEntry(
    patientId: string,
    planId: string,
    toothNumber: number,
    surfaces: readonly Surface[],
    option: TherapeuticOption
  ): Promise<PlannedTreatmentItem | null> {
    const payload = buildPlannedTreatmentPayload(toothNumber, surfaces, option)
    const created = await createTreatment(patientId, payload)
    if (!created) return null

    let item: PlannedTreatmentItem | null = null
    try {
      item = (await addItem(planId, { treatment_id: created.id })) ?? null
    } catch {
      item = null
    }

    if (!item) {
      try {
        await deleteTreatment(created.id)
      } catch {
        // Best-effort cleanup to avoid leaving an orphan planned treatment.
      }
      return null
    }

    return item
  }

  async function planDiagnosisBatch(
    patientId: string,
    planId: string,
    selections: readonly DiagnosisPlanSelection[]
  ): Promise<{ added: number, failed: number }> {
    let added = 0
    let failed = 0

    for (const { entry, option } of selections) {
      const item = await planDiagnosisEntry(
        patientId,
        planId,
        entry.toothNumber,
        entry.surfaces,
        option
      )
      if (item) {
        added++
      } else {
        failed++
      }
    }

    return { added, failed }
  }

  return {
    planDiagnosisEntry,
    planDiagnosisBatch
  }
}
