// Treatment-plan slot registrations.
//
// Clinical-notes-related slots (patient.timeline.treatments,
// patient.summary.feed, odontogram.diagnosis.sidebar,
// odontogram.condition.actions) are owned by the ``clinical_notes``
// module since issue #60.
import { defineAsyncComponent, watch } from 'vue'
import { registerSlot } from '~~/app/composables/useModuleSlots'
import { PERMISSIONS } from '~~/app/config/permissions'
import { useUnifiedOdontogramSetting } from '../composables/useUnifiedOdontogramSetting'

export default defineNuxtPlugin(() => {
  const { currentClinic } = useClinicState()
  const { can } = usePermissions()
  const unifiedSetting = useUnifiedOdontogramSetting()

  // Keep the per-clinic flag resolved before ClinicalTab renders so there is no
  // flicker between the classic diagnosis view and the unified odontogram.
  watch(
    [() => currentClinic.value?.id, () => can(PERMISSIONS.treatmentPlans.read)],
    ([clinicId, canRead]) => {
      unifiedSetting.syncFromClinic()
      if (clinicId && canRead) {
        void unifiedSetting.load()
      }
    },
    { immediate: true }
  )

  // Patient Clinical › Diagnosis — optional replacement view when the clinic
  // enables the single odontogram. Patients exposes `patient.diagnosis.view`
  // and knows nothing about treatment_plan or this setting.
  registerSlot('patient.diagnosis.view', {
    id: 'treatment_plan.patient.diagnosis.view',
    component: defineAsyncComponent(
      () => import('../components/clinical/UnifiedOdontogramView.vue')
    ),
    order: 10,
    permission: PERMISSIONS.treatmentPlans.read,
    condition: () => unifiedSetting.enabled.value
  })
  // Patient Resumen — active-plan smart card. The patients module
  // exposes the ``patient.summary.cards`` slot and never imports
  // anything from treatment_plan; this registration is the contract.
  registerSlot('patient.summary.cards', {
    id: 'treatment_plan.patient.summary.cards.plan',
    component: defineAsyncComponent(
      () => import('../components/summary/PlanCard.vue')
    ),
    order: 10,
    permission: PERMISSIONS.treatmentPlans.read
  })

  // Post-completion follow-up: linked plan treatments the visit left
  // unmarked, with one-click "mark as performed" (#207). Rendered by
  // agenda's CompletionFollowupHost; the slot is the only contract.
  registerSlot('appointment.completed.followup', {
    id: 'treatment_plan.appointment.mark-performed-prompt',
    component: defineAsyncComponent(
      () => import('../components/clinical/MarkPerformedFollowupPrompt.vue')
    ),
    order: 5,
    permission: PERMISSIONS.treatmentPlans.write
  })

  // "New quote" form — tells reception the patient already has a plan
  // without a quote and sends them to generate it from the plan (#177).
  registerSlot('budget.new.form', {
    id: 'treatment_plan.budget.new.form.plan-hint',
    component: defineAsyncComponent(
      () => import('../components/budget/NewBudgetPlanHint.vue')
    ),
    order: 10,
    permission: PERMISSIONS.treatmentPlans.read
  })
})
