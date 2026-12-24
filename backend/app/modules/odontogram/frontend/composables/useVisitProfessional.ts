import type { ApiResponse, Appointment, PaginatedResponse } from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'
import { clinicToday, parseWallClock, toISODate } from '~~/app/utils/wallClock'

const activeStatuses: Appointment['status'][] = ['scheduled', 'confirmed', 'checked_in', 'in_treatment']

function isOnClinicDay(startTime: string | null | undefined, day: string): boolean {
  if (!startTime) return false
  try {
    return toISODate(parseWallClock(startTime)) === day
  } catch {
    return false
  }
}

/** Agenda provides an optional suggestion. Odontogram still validates the chosen professional. */
export function useVisitProfessional() {
  const api = useApi()
  const route = useRoute()
  const { can } = usePermissions()
  const { currentClinic } = useClinicState()

  return async (patientId: string): Promise<string | null> => {
    if (!can(PERMISSIONS.appointments.read)) return null
    const day = clinicToday(currentClinic.value?.timezone)
    try {
      const explicitId = route.query.appointmentId
      if (typeof explicitId === 'string' && /^[\da-f-]{36}$/i.test(explicitId)) {
        try {
          const { data } = await api.get<ApiResponse<Appointment>>(
            `/api/v1/agenda/appointments/${explicitId}`, { errorToast: false }
          )
          if (
            data.patient_id === patientId
            && (activeStatuses.includes(data.status) || data.status === 'completed')
            && isOnClinicDay(data.start_time, day)
          ) {
            return data.professional_id ?? null
          }
        } catch {
          // Ignore an invalid or inaccessible appointmentId hint and fall back to today's list.
        }
      }

      const params = new URLSearchParams({
        patient_id: patientId,
        start_date: `${day}T00:00:00`,
        end_date: `${day}T23:59:59.999999`,
        page_size: '100'
      })
      const { data, total } = await api.get<PaginatedResponse<Appointment>>(
        `/api/v1/agenda/appointments?${params}`, { errorToast: false }
      )
      if (total > data.length) return null
      const eligible = data.filter(appointment =>
        appointment.patient_id === patientId
        && activeStatuses.includes(appointment.status)
        && isOnClinicDay(appointment.start_time, day))
      const inTreatment = eligible.filter(appointment => appointment.status === 'in_treatment')
      const candidates = inTreatment.length ? inTreatment : eligible
      return candidates.length === 1 ? candidates[0]?.professional_id ?? null : null
    } catch {
      return null
    }
  }
}
