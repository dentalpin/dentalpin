import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { useVisitProfessional } from '#module-layers/odontogram/frontend/composables/useVisitProfessional'
import { clinicToday } from '~~/app/utils/wallClock'

const { get, routeQuery, granted, clinic } = vi.hoisted(() => ({
  get: vi.fn(),
  routeQuery: { value: {} as Record<string, string | undefined> },
  granted: { value: new Set<string>() },
  clinic: { value: { timezone: 'Europe/Madrid' } as { timezone?: string } | null }
}))

mockNuxtImport('useApi', () => () => ({ get }))
mockNuxtImport('useRoute', () => () => ({ query: routeQuery.value }))
mockNuxtImport('useClinicState', () => () => ({ currentClinic: ref(clinic.value) }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))

const PATIENT = '00000000-0000-4000-8000-000000000010'
const OTHER_PATIENT = '00000000-0000-4000-8000-000000000020'
const PROF_A = '44444444-4444-4444-8444-444444444441'
const PROF_B = '44444444-4444-4444-8444-444444444442'
const APPT_ID = '44000000-0000-4000-8000-000000000001'

function todayIso(hour = '10:00:00'): string {
  return `${clinicToday('Europe/Madrid')}T${hour}+01:00`
}

function otherDayIso(): string {
  const [y, m, d] = clinicToday('Europe/Madrid').split('-').map(Number)
  const prev = new Date(y!, m! - 1, d! - 1)
  const yyyy = prev.getFullYear()
  const mm = String(prev.getMonth() + 1).padStart(2, '0')
  const dd = String(prev.getDate()).padStart(2, '0')
  return `${yyyy}-${mm}-${dd}T10:00:00+01:00`
}

beforeEach(() => {
  granted.value = new Set(['agenda.appointments.read'])
  routeQuery.value = {}
  clinic.value = { timezone: 'Europe/Madrid' }
  get.mockReset()
})

describe('useVisitProfessional', () => {
  it('returns the professional of a single active appointment today', async () => {
    get.mockResolvedValue({
      data: [{
        id: APPT_ID,
        patient_id: PATIENT,
        professional_id: PROF_B,
        status: 'confirmed',
        start_time: todayIso()
      }],
      total: 1
    })
    const resolve = useVisitProfessional()
    expect(await resolve(PATIENT)).toBe(PROF_B)
  })

  it('returns null when there are multiple active appointments today and none is in_treatment', async () => {
    get.mockResolvedValue({
      data: [
        { id: 'a1', patient_id: PATIENT, professional_id: PROF_A, status: 'scheduled', start_time: todayIso('09:00:00') },
        { id: 'a2', patient_id: PATIENT, professional_id: PROF_B, status: 'confirmed', start_time: todayIso('11:00:00') }
      ],
      total: 2
    })
    const resolve = useVisitProfessional()
    expect(await resolve(PATIENT)).toBeNull()
  })

  it('prefers the single in_treatment appointment when multiple active appointments exist today', async () => {
    get.mockResolvedValue({
      data: [
        { id: 'a1', patient_id: PATIENT, professional_id: PROF_A, status: 'scheduled', start_time: todayIso('09:00:00') },
        { id: 'a2', patient_id: PATIENT, professional_id: PROF_B, status: 'in_treatment', start_time: todayIso('11:00:00') }
      ],
      total: 2
    })
    const resolve = useVisitProfessional()
    expect(await resolve(PATIENT)).toBe(PROF_B)
  })

  it('ignores appointments from another day, cancelled, or belonging to another patient', async () => {
    get.mockResolvedValue({
      data: [
        { id: 'a1', patient_id: PATIENT, professional_id: PROF_A, status: 'confirmed', start_time: otherDayIso() },
        { id: 'a2', patient_id: PATIENT, professional_id: PROF_A, status: 'cancelled', start_time: todayIso('10:00:00') },
        { id: 'a3', patient_id: OTHER_PATIENT, professional_id: PROF_B, status: 'in_treatment', start_time: todayIso('11:00:00') }
      ],
      total: 3
    })
    const resolve = useVisitProfessional()
    expect(await resolve(PATIENT)).toBeNull()
  })

  it('ignores appointmentId in the URL when it belongs to another patient', async () => {
    routeQuery.value = { appointmentId: APPT_ID }
    get.mockImplementation(async (url: string) => {
      if (url.endsWith(APPT_ID)) {
        return {
          data: {
            id: APPT_ID,
            patient_id: OTHER_PATIENT,
            professional_id: PROF_B,
            status: 'in_treatment',
            start_time: todayIso()
          }
        }
      }
      return { data: [], total: 0 }
    })
    const resolve = useVisitProfessional()
    expect(await resolve(PATIENT)).toBeNull()
  })

  it('ignores appointmentId in the URL when it is cancelled or from another day', async () => {
    routeQuery.value = { appointmentId: APPT_ID }
    get.mockImplementation(async (url: string) => {
      if (url.endsWith(APPT_ID)) {
        return {
          data: {
            id: APPT_ID,
            patient_id: PATIENT,
            professional_id: PROF_B,
            status: 'cancelled',
            start_time: todayIso()
          }
        }
      }
      return { data: [], total: 0 }
    })
    const resolve = useVisitProfessional()
    expect(await resolve(PATIENT)).toBeNull()

    get.mockImplementation(async (url: string) => {
      if (url.endsWith(APPT_ID)) {
        return {
          data: {
            id: APPT_ID,
            patient_id: PATIENT,
            professional_id: PROF_B,
            status: 'confirmed',
            start_time: otherDayIso()
          }
        }
      }
      return { data: [], total: 0 }
    })
    expect(await resolve(PATIENT)).toBeNull()
  })
})
