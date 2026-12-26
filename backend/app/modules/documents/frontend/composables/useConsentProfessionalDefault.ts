import { PERMISSIONS } from '~~/app/config/permissions'
import { useActiveModulesState, useModules } from '~~/app/composables/useModules'
import type { PaginatedResponse, Professional } from '~~/app/types'

export type ConsentProfessionalSource
  = | 'today_appointment'
    | 'treatment_plan'
    | 'current_user'
    | null

export interface ConsentProfessionalSuggestion {
  professionalId: string | null
  source: ConsentProfessionalSource
}

interface AgendaAppointmentBrief {
  id: string
  status: string
  professional_id?: string | null
}

interface TreatmentPlanBrief {
  id: string
  status: string
  assigned_professional_id?: string | null
}

interface TreatmentPlanDetailBrief {
  items?: Array<{
    status: string
    assigned_professional_id?: string | null
  }>
}

function clinicTodayIso(timezone?: string | null): string {
  const now = new Date()
  if (timezone) {
    try {
      return new Intl.DateTimeFormat('en-CA', {
        timeZone: timezone,
        year: 'numeric',
        month: '2-digit',
        day: '2-digit'
      }).format(now)
    } catch {
      // Fall back to local calendar day below.
    }
  }
  const year = now.getFullYear()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

/**
 * Resolve the default practitioner for a patient's consent without declaring
 * hard module dependencies on ``agenda`` or ``treatment_plan``.
 *
 * Priority order:
 * 1. Today's non-cancelled appointment for the patient (if ``agenda`` is active).
 * 2. Assigned practitioner on an active treatment plan / item (if ``treatment_plan`` is active).
 * 3. Current logged-in user, only if they are an active clinic practitioner.
 * 4. None (empty — forces an explicit choice).
 */
export function useConsentProfessionalDefault() {
  const api = useApi()
  const { user } = useAuth()
  const { can } = usePermissions()
  const { currentClinic } = useClinic()
  const { ensureLoaded } = useModules()
  const activeModules = useActiveModulesState()

  function isModuleActive(name: string): boolean {
    const list = activeModules.value
    if (!list) return false
    return list.some(m => m.name === name)
  }

  async function resolveDefault(
    patientId: string,
    professionals: readonly Professional[]
  ): Promise<ConsentProfessionalSuggestion> {
    const validIds = new Set(professionals.map(p => p.id))
    if (validIds.size === 0) {
      return { professionalId: null, source: null }
    }

    if (activeModules.value === null) {
      await ensureLoaded().catch(() => {})
    }

    // (a) Today's non-cancelled appointment for this patient.
    if (patientId && isModuleActive('agenda') && can(PERMISSIONS.appointments.read)) {
      try {
        const today = clinicTodayIso(currentClinic.value?.timezone)
        const response = await api.get<PaginatedResponse<AgendaAppointmentBrief>>(
          '/api/v1/agenda/appointments',
          {
            query: {
              patient_id: patientId,
              start_date: `${today}T00:00:00`,
              end_date: `${today}T23:59:59`,
              page_size: 50
            },
            errorToast: false
          }
        )
        const match = (response.data || []).find(
          apt =>
            apt.status !== 'cancelled'
            && apt.professional_id
            && validIds.has(apt.professional_id)
        )
        if (match?.professional_id) {
          return { professionalId: match.professional_id, source: 'today_appointment' }
        }
      } catch {
        // Optional cross-module lookup: fall through cleanly.
      }
    }

    // (b) Assigned practitioner on the patient's active treatment plan / treatment.
    if (patientId && isModuleActive('treatment_plan') && can(PERMISSIONS.treatmentPlans.read)) {
      try {
        const response = await api.get<PaginatedResponse<TreatmentPlanBrief>>(
          `/api/v1/treatment_plan/treatment-plans/patient/${encodeURIComponent(patientId)}`,
          { query: { page_size: 20 }, errorToast: false }
        )
        const activePlans = (response.data || []).filter(p => p.status === 'active')
        const planWithPro = activePlans.find(
          p => p.assigned_professional_id && validIds.has(p.assigned_professional_id)
        )
        if (planWithPro?.assigned_professional_id) {
          return { professionalId: planWithPro.assigned_professional_id, source: 'treatment_plan' }
        }
        // Fallback: check individual pending/active items inside the first active plan.
        const firstActive = activePlans[0]
        if (firstActive) {
          const detail = await api.get<{ data: TreatmentPlanDetailBrief }>(
            `/api/v1/treatment_plan/treatment-plans/${encodeURIComponent(firstActive.id)}`,
            { errorToast: false }
          )
          const itemWithPro = (detail.data?.items || []).find(
            item =>
              item.status !== 'cancelled'
              && item.assigned_professional_id
              && validIds.has(item.assigned_professional_id)
          )
          if (itemWithPro?.assigned_professional_id) {
            return { professionalId: itemWithPro.assigned_professional_id, source: 'treatment_plan' }
          }
        }
      } catch {
        // Optional cross-module lookup: fall through cleanly.
      }
    }

    // (c) Current user, ONLY if they appear in the clinic's active professionals list.
    const currentId = user.value?.id
    if (currentId && validIds.has(currentId)) {
      return { professionalId: currentId, source: 'current_user' }
    }

    // (d) Empty — staff must pick a practitioner explicitly.
    return { professionalId: null, source: null }
  }

  return { resolveDefault }
}
