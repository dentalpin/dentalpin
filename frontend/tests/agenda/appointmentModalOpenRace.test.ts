import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import AppointmentModal from '../../module_layers/agenda/frontend/components/clinical/AppointmentModal.vue'

// #1406: the agenda reuses one AppointmentModal. Opening it awaited the
// professionals/settings fetches before filling the form, while the dialog
// and its duration chips were already live. A chip clicked during that wait
// was undone when the fetches returned, and the save sent no end_time.

const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), patch: vi.fn(), put, del: vi.fn(), raw: vi.fn() }))

const patient = { id: 'patient-A', first_name: 'Ana', last_name: 'Alpha', phone: '600000001' }
const professional = { id: 'prof-1', first_name: 'Pat', last_name: 'Pro' }

// The professionals request stays pending until the test releases it.
let releaseProfessionals: () => void = () => {}

function appointmentOf(id: string, start: string, end: string) {
  return {
    id,
    clinic_id: 'clinic-1',
    patient_id: patient.id,
    patient,
    professional_id: professional.id,
    start_time: start,
    end_time: end,
    cabinet: null,
    status: 'scheduled',
    treatments: []
  }
}

beforeEach(() => {
  get.mockReset()
  put.mockReset()
  put.mockImplementation(async (_path: string, body: Record<string, unknown>) => ({ data: { id: 'apt', ...body } }))
  get.mockImplementation((path: string) => {
    if (path.startsWith('/api/v1/auth/professionals')) {
      return new Promise((resolve) => {
        releaseProfessionals = () => resolve({ data: [professional] })
      })
    }
    if (path.includes('/schedules/availability')) return Promise.reject(Object.assign(new Error('nf'), { statusCode: 404 }))
    return Promise.resolve({ data: [] })
  })
  // CI's frontend-test registers no module layers, so the layer
  // composables these components auto-import are absent there. Locally
  // (layers registered) the real ones run on top of the mocked useApi.
  vi.stubGlobal('useTreatmentPlans', () => ({ fetchPatientPendingItems: async () => [] }))
  vi.stubGlobal('useCatalog', () => ({ formatPrice: (v: number) => String(v) }))
  vi.stubGlobal('useAppointments', () => ({
    createAppointment: vi.fn(),
    // Same wire call as the real composable, so one assertion covers both.
    updateAppointment: async (id: string, data: Record<string, unknown>) => (await put(`/api/v1/agenda/appointments/${id}`, data)).data,
    cancelAppointment: vi.fn()
  }))
  vi.stubGlobal('useNotificationSettings', () => ({ fetchSettings: vi.fn(async () => {}), getAutoSendStatus: () => true }))
  vi.stubGlobal('useClinicNotificationChannels', () => ({ buttonsForPatient: () => [], preferredChannel: ref(null) }))
  vi.stubGlobal('useNotificationSend', () => ({ sendConfirmation: vi.fn(), sendReminder: vi.fn(), sendCancellation: vi.fn(), isSending: ref(false) }))
  vi.stubGlobal('useScheduleAvailability', () => ({ fetch: async () => null, fetchOpenRanges: async () => [] }))
  vi.stubGlobal('useAppointmentNotesIndicator', () => ({ fetchFor: vi.fn() }))
})

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

type Vm = Record<string, unknown> & { formData: { date: string, startTime: string, duration: number } }

describe('AppointmentModal open race (#1406)', () => {
  it('keeps a duration picked while the open-time fetches are still pending', async () => {
    const appointment = appointmentOf('apt-1', '2026-12-01T10:00:00', '2026-12-01T11:15:00')
    const wrapper = await mountSuspended(AppointmentModal, { props: { open: false, appointment } })
    await wrapper.setProps({ open: true })
    await flushPromises()

    const vm = wrapper.vm as unknown as Vm
    // The user picks 45 min before /auth/professionals has answered.
    vm.formData.duration = 45
    await flushPromises()

    releaseProfessionals()
    await flushPromises()

    expect(vm.formData.duration).toBe(45)
    await (vm.handleSave as () => Promise<void>)()
    await flushPromises()
    const body = put.mock.calls.at(-1)?.[1] as Record<string, unknown>
    expect(body).toHaveProperty('end_time')
  })

  it('does not let a stale create-mode open overwrite the appointment opened after it', async () => {
    const wrapper = await mountSuspended(AppointmentModal, {
      props: { open: false, initialDate: new Date('2026-12-05T00:00:00'), initialTime: '16:00' }
    })
    await wrapper.setProps({ open: true }) // create mode, waits for professionals
    await flushPromises()
    const firstRelease = releaseProfessionals
    await wrapper.setProps({ open: false })
    await flushPromises()

    const appointment = appointmentOf('apt-2', '2026-12-01T10:00:00', '2026-12-01T10:45:00')
    await wrapper.setProps({ appointment })
    await wrapper.setProps({ open: true })
    await flushPromises()

    firstRelease()
    releaseProfessionals()
    await flushPromises()

    const vm = wrapper.vm as unknown as Vm
    expect(vm.formData.date).toBe('2026-12-01')
    expect(vm.formData.startTime).toBe('10:00')
    expect(vm.formData.duration).toBe(45)
  })
})
