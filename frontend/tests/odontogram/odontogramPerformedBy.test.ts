import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, ref } from 'vue'
import OdontogramChart from '#module-layers/odontogram/frontend/components/odontogram/OdontogramChart.vue'
import PerformedTreatmentFields from '#module-layers/odontogram/frontend/components/odontogram/PerformedTreatmentFields.vue'
import TreatmentBar from '#module-layers/odontogram/frontend/components/odontogram/TreatmentBar.vue'
import { useOdontogram } from '#module-layers/odontogram/frontend/composables/useOdontogram'
import { useOdontogramData } from '#module-layers/odontogram/frontend/composables/useOdontogramData'
import { useOdontogramTimeline } from '#module-layers/odontogram/frontend/composables/useOdontogramTimeline'
import { useTreatments } from '#module-layers/odontogram/frontend/composables/useTreatments'
import { useVisitProfessional } from '#module-layers/odontogram/frontend/composables/useVisitProfessional'
import { useTreatmentCatalog } from '#module-layers/catalog/frontend/composables/useTreatmentCatalog'
import { clinicToday } from '~~/app/utils/wallClock'

// A click selects the tooth. Only confirming the preview records the treatment.
const APPOINTMENT = '44000000-0000-4000-8000-000000000001'
const CROWN_TITLE = 'Synthetic crown'

const { get, post, patch, granted, authUser, routeQuery } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
  granted: { value: new Set<string>() },
  authUser: { value: null as { id: string } | null },
  routeQuery: { value: {} as Record<string, string | undefined> }
}))

const { put, notify } = vi.hoisted(() => ({ put: vi.fn(), notify: vi.fn() }))
mockNuxtImport('useToast', () => () => ({ add: notify }))
mockNuxtImport('useApi', () => () => ({
  get,
  post,
  put,
  patch,
  del: vi.fn()
}))
mockNuxtImport('useAuth', () => () => ({ user: ref(authUser.value) }))
mockNuxtImport('useRoute', () => () => ({ query: routeQuery.value }))
mockNuxtImport('useClinicState', () => () => ({ currentClinic: ref({ timezone: 'Europe/Madrid' }) }))
mockNuxtImport('useCurrency', () => () => ({ symbol: () => '€', format: (value: string) => `${value} €` }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(false)
}))

vi.stubGlobal('useOdontogram', useOdontogram)
vi.stubGlobal('useOdontogramData', useOdontogramData)
vi.stubGlobal('useOdontogramTimeline', useOdontogramTimeline)
vi.stubGlobal('useTreatments', useTreatments)
vi.stubGlobal('useVisitProfessional', useVisitProfessional)
vi.stubGlobal('useTreatmentCatalog', useTreatmentCatalog)
vi.stubGlobal('useTreatmentPlans', () => ({ addItem: vi.fn() }))
vi.stubGlobal('usePerformedToast', () => ({ show: vi.fn() }))
afterAll(() => vi.unstubAllGlobals())

const PATIENT = '00000000-0000-4000-8000-000000000010'
const PATIENT_2 = '00000000-0000-4000-8000-000000000020'
const RECEPTIONIST = { id: '99999999-9999-4999-8999-999999999999' }
const PROF_A = { id: '44444444-4444-4444-8444-444444444441', first_name: 'Clara', last_name: 'Sintetica' }
const PROF_B = { id: '44444444-4444-4444-8444-444444444442', first_name: 'Diego', last_name: 'Prueba' }

function todayIso(hour = '10:00:00'): string {
  return `${clinicToday('Europe/Madrid')}T${hour}+01:00`
}

function yesterdayIso(): string {
  const [y, m, d] = clinicToday('Europe/Madrid').split('-').map(Number)
  const prev = new Date(y!, m! - 1, d! - 1)
  const yyyy = prev.getFullYear()
  const mm = String(prev.getMonth() + 1).padStart(2, '0')
  const dd = String(prev.getDate()).padStart(2, '0')
  return `${yyyy}-${mm}-${dd}T10:00:00+01:00`
}

const crown = {
  id: '55555555-5555-4555-8555-555555555551',
  internal_code: 'CRN-1',
  names: { en: 'Synthetic crown', es: 'Corona sintética' },
  default_price: '250.00',
  treatment_scope: 'tooth',
  requires_surfaces: false,
  is_diagnostic: false,
  pricing_strategy: 'flat',
  odontogram_treatment_type: 'crown',
  visualization_rules: [],
  visualization_config: {},
  clinical_category: 'restauradora',
  category_key: 'restorative',
  category_names: { en: 'Restorative' }
}

const checkup = {
  ...crown,
  id: '55555555-5555-4555-8555-555555555552',
  internal_code: 'GLB-1',
  names: { en: 'Synthetic checkup', es: 'Revisión sintética' },
  treatment_scope: 'global_mouth',
  odontogram_treatment_type: null,
  clinical_category: 'diagnostico',
  category_key: 'diagnostico',
  category_names: { en: 'Diagnosis' }
}

const ToothQuadrantStub = defineComponent({
  name: 'ToothQuadrant',
  props: {
    teeth: { type: Array, default: () => [] },
    pendingTreatment: { type: Object, default: null }
  },
  emits: ['toothClick', 'surfaceClick', 'toothContextMenu', 'toothHover', 'editTreatment'],
  template: '<div class="quadrant-stub" />'
})

interface StubOptions {
  explicitAppointment?: Record<string, unknown> | null
  todayAppointments?: Array<Record<string, unknown>>
}

function stubApi(opts: StubOptions = {}) {
  const {
    explicitAppointment = {
      id: APPOINTMENT,
      patient_id: PATIENT,
      professional_id: PROF_B.id,
      status: 'checked_in',
      start_time: todayIso()
    },
    todayAppointments = []
  } = opts

  get.mockImplementation(async (url: string) => {
    if (url.includes('/auth/professionals')) return { data: [PROF_A, PROF_B] }
    if (url.endsWith(APPOINTMENT)) {
      if (!explicitAppointment) throw new Error('404')
      return { data: explicitAppointment }
    }
    if (url.includes('/agenda/appointments?')) {
      return { data: todayAppointments, total: todayAppointments.length }
    }
    if (url.includes('/catalog/odontogram-treatments')) return { data: [crown, checkup] }
    if (url.includes('/timeline')) return { data: { dates: [], total: 0 } }
    if (url.includes('/treatments')) return { data: [], total: 0 }
    if (url.includes('/odontogram')) return { data: { patient_id: PATIENT, teeth: [] } }
    return { data: [] }
  })
}

function stubPreviewAndCreate(price: string | null = '250.00') {
  post.mockImplementation(async (url: string, body: Record<string, unknown>) => {
    if (url.endsWith('/price-preview')) {
      return { data: { price, catalog_names: { en: CROWN_TITLE } } }
    }
    return {
      data: {
        id: body.performed_request_id ?? 'tr-tooth',
        status: 'performed',
        scope: 'tooth',
        clinical_type: 'crown',
        performed_by: body.performed_by,
        teeth: [{ tooth_number: (body.tooth_numbers as number[] | undefined)?.[0] ?? 16 }]
      }
    }
  })
}

const mountedWrappers: Array<{ unmount: () => void }> = []

afterEach(() => {
  while (mountedWrappers.length) {
    mountedWrappers.pop()?.unmount()
  }
})

async function mountChart(mode: 'diagnosis' | 'planning' | 'full' = 'diagnosis', patientId = PATIENT) {
  const wrapper = await mountSuspended(OdontogramChart, {
    attachTo: document.body,
    props: { patientId, mode },
    global: {
      components: { PerformedTreatmentFields, TreatmentBar },
      stubs: {
        ToothQuadrant: ToothQuadrantStub,
        UModal: defineComponent({
          props: { open: Boolean },
          template: '<div v-if="open" role="dialog"><slot name="body" /><slot name="footer" /></div>'
        }),
        GlobalTreatmentsStrip: true,
        OdontogramLegend: true,
        TreatmentListSection: true,
        ChangeHistorySection: true,
        SurfaceSelectorPopup: true,
        TreatmentEditModal: true,
        MultiToothConfirmPopup: true,
        TimelineSlider: true,
        SegmentedControl: true
      }
    }
  })
  mountedWrappers.push(wrapper)
  await flushPromises()
  return wrapper
}

async function openCrownPopup(wrapper: Awaited<ReturnType<typeof mountChart>>, tooth = 16, toggleFirst = true) {
  if (toggleFirst) {
    await wrapper.find('[data-testid="record-performed-toggle"]').trigger('click')
    await flushPromises()
  }
  const tab = wrapper.findAll('button.category-tab').find(b => /Restorative|Restauradora/i.test(b.text()))
  await tab!.trigger('click')
  const button = wrapper.findAll('button.treatment-btn').find(b => b.text().includes(CROWN_TITLE))
  await button!.trigger('click')
  wrapper.findComponent(ToothQuadrantStub).vm.$emit('toothClick', tooth)
  await flushPromises()
}

function recordButton(wrapper: Awaited<ReturnType<typeof mountChart>>) {
  return wrapper.get('[role="dialog"]').findAll('button').find(b => /Record|Registrar/.test(b.text()))!
}

beforeEach(() => {
  granted.value = new Set(['odontogram.treatments.write', 'odontogram.treatments.price_override', 'agenda.appointments.read'])
  authUser.value = RECEPTIONIST
  routeQuery.value = { appointmentId: APPOINTMENT }
  get.mockReset()
  post.mockReset()
  patch.mockReset()
  stubApi()
})

describe('OdontogramChart performed confirmation', () => {
  it('previews the selected tooth, defaults to the appointment professional and records an edited amount', async () => {
    stubPreviewAndCreate('250.00')
    const wrapper = await mountChart('diagnosis')
    await openCrownPopup(wrapper, 16)

    expect(post).toHaveBeenCalledExactlyOnceWith(
      `/api/v1/odontogram/patients/${PATIENT}/treatments/price-preview`,
      expect.objectContaining({ tooth_numbers: [16] }), expect.anything()
    )
    expect(wrapper.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBe(PROF_B.id)
    const dialog = wrapper.get('[role="dialog"]')
    expect(dialog.text()).toContain('From the appointment')
    await dialog.get('input').setValue('0,00')
    await recordButton(wrapper).trigger('click')
    await flushPromises()

    expect(post).toHaveBeenLastCalledWith(
      `/api/v1/odontogram/patients/${PATIENT}/treatments`,
      expect.objectContaining({
        tooth_numbers: [16], performed_by: PROF_B.id, price: '0.00',
        performed_request_id: expect.any(String)
      }), expect.anything()
    )
    expect(patch).not.toHaveBeenCalled()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('leaves professional empty and disables Record for non-professional user without appointment', async () => {
    routeQuery.value = {}
    authUser.value = RECEPTIONIST
    stubApi({ todayAppointments: [] })
    stubPreviewAndCreate('250.00')

    const wrapper = await mountChart('diagnosis')
    await openCrownPopup(wrapper, 16)

    const dialog = wrapper.get('[role="dialog"]')
    expect(wrapper.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBeNull()
    expect(dialog.text()).not.toContain('From the appointment')
    expect(recordButton(wrapper).attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('fills current professional without "From the appointment" when there is no appointment', async () => {
    routeQuery.value = {}
    authUser.value = { id: PROF_A.id }
    stubApi({ todayAppointments: [] })
    stubPreviewAndCreate('250.00')

    const wrapper = await mountChart('diagnosis')
    await openCrownPopup(wrapper, 16)

    const dialog = wrapper.get('[role="dialog"]')
    expect(wrapper.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBe(PROF_A.id)
    expect(dialog.text()).not.toContain('From the appointment')
    expect(recordButton(wrapper).attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('fills appointment professional with "From the appointment" when there is one active appointment today', async () => {
    routeQuery.value = {}
    authUser.value = RECEPTIONIST
    stubApi({
      todayAppointments: [{
        id: APPOINTMENT,
        patient_id: PATIENT,
        professional_id: PROF_B.id,
        status: 'confirmed',
        start_time: todayIso()
      }]
    })
    stubPreviewAndCreate('250.00')

    const wrapper = await mountChart('diagnosis')
    await openCrownPopup(wrapper, 16)

    const dialog = wrapper.get('[role="dialog"]')
    expect(wrapper.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBe(PROF_B.id)
    expect(dialog.text()).toContain('From the appointment')
    expect(recordButton(wrapper).attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('does not propose an appointment when multiple active appointments exist today and none is in_treatment', async () => {
    routeQuery.value = {}
    authUser.value = RECEPTIONIST
    stubApi({
      todayAppointments: [
        { id: 'a1', patient_id: PATIENT, professional_id: PROF_A.id, status: 'scheduled', start_time: todayIso('09:00:00') },
        { id: 'a2', patient_id: PATIENT, professional_id: PROF_B.id, status: 'confirmed', start_time: todayIso('12:00:00') }
      ]
    })
    stubPreviewAndCreate('250.00')

    const wrapper = await mountChart('diagnosis')
    await openCrownPopup(wrapper, 16)

    expect(wrapper.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBeNull()
    expect(wrapper.get('[role="dialog"]').text()).not.toContain('From the appointment')
    expect(recordButton(wrapper).attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('ignores appointments from another day, cancelled, or for another patient', async () => {
    routeQuery.value = {}
    authUser.value = RECEPTIONIST
    stubApi({
      todayAppointments: [
        { id: 'a1', patient_id: PATIENT, professional_id: PROF_A.id, status: 'confirmed', start_time: yesterdayIso() },
        { id: 'a2', patient_id: PATIENT, professional_id: PROF_A.id, status: 'cancelled', start_time: todayIso('10:00:00') },
        { id: 'a3', patient_id: PATIENT_2, professional_id: PROF_B.id, status: 'in_treatment', start_time: todayIso('11:00:00') }
      ]
    })
    stubPreviewAndCreate('250.00')

    const wrapper = await mountChart('diagnosis')
    await openCrownPopup(wrapper, 16)

    expect(wrapper.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBeNull()
    expect(recordButton(wrapper).attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('ignores appointmentId in the URL when it belongs to another patient', async () => {
    routeQuery.value = { appointmentId: APPOINTMENT }
    authUser.value = RECEPTIONIST
    stubApi({
      explicitAppointment: {
        id: APPOINTMENT,
        patient_id: PATIENT_2,
        professional_id: PROF_B.id,
        status: 'in_treatment',
        start_time: todayIso()
      },
      todayAppointments: []
    })
    stubPreviewAndCreate('250.00')

    const wrapper = await mountChart('diagnosis')
    await openCrownPopup(wrapper, 16)

    expect(wrapper.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBeNull()
    expect(wrapper.get('[role="dialog"]').text()).not.toContain('From the appointment')
    expect(recordButton(wrapper).attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('renders amount read-only without odontogram.treatments.price_override and omits price override', async () => {
    granted.value = new Set(['odontogram.treatments.write', 'agenda.appointments.read'])
    stubPreviewAndCreate('250.00')

    const wrapper = await mountChart('diagnosis')
    await openCrownPopup(wrapper, 16)

    const dialog = wrapper.get('[role="dialog"]')
    expect(dialog.find('input').exists()).toBe(false)
    expect(dialog.text()).toContain('250.00')
    await recordButton(wrapper).trigger('click')
    await flushPromises()

    expect(post).toHaveBeenLastCalledWith(
      `/api/v1/odontogram/patients/${PATIENT}/treatments`,
      expect.objectContaining({
        performed_by: PROF_B.id,
        quoted_price: '250.00',
        price: undefined
      }), expect.anything()
    )
    wrapper.unmount()
  })

  it('confirms on Enter when ready and cancels on Escape', async () => {
    stubPreviewAndCreate('250.00')
    const wrapper = await mountChart('diagnosis')
    await openCrownPopup(wrapper, 16)

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }))
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(post).toHaveBeenCalledTimes(1)

    await openCrownPopup(wrapper, 16, false)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)
    const input = wrapper.get('[role="dialog"]').get('input')
    await input.setValue('210.00')
    input.element.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(post).toHaveBeenLastCalledWith(
      `/api/v1/odontogram/patients/${PATIENT}/treatments`,
      expect.objectContaining({ tooth_numbers: [16], performed_by: PROF_B.id, price: '210.00' }), expect.anything()
    )

    // Enter also works when dispatched at window level (modal open, focus not on a button)
    await openCrownPopup(wrapper, 17, false)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true }))
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(post).toHaveBeenLastCalledWith(
      `/api/v1/odontogram/patients/${PATIENT}/treatments`,
      expect.objectContaining({ tooth_numbers: [17], performed_by: PROF_B.id }), expect.anything()
    )
    wrapper.unmount()
  })

  it('blocks Enter when disabled, loading, in error, or when the professional dropdown is open', async () => {
    // 1. Disabled (no professional for receptionist, no appointment)
    routeQuery.value = {}
    authUser.value = RECEPTIONIST
    stubApi({ todayAppointments: [] })
    stubPreviewAndCreate('250.00')
    const wrapper = await mountChart('diagnosis')
    await openCrownPopup(wrapper, 16)

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true }))
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)
    expect(post).toHaveBeenCalledTimes(1)

    // 2. Dropdown open: select a professional so it is ready, open dropdown, press Enter -> blocked
    const select = wrapper.findComponent({ name: 'PerformedBySelect' })
    select.vm.$emit('update:modelValue', PROF_A.id)
    select.vm.$emit('update:open', true)
    await flushPromises()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true }))
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)
    expect(post).toHaveBeenCalledTimes(1)

    // Close dropdown and test Escape when dropdown open vs closed
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }))
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)

    select.vm.$emit('update:open', false)
    await flushPromises()

    // 3. Invalid amount (error state) -> Enter blocked
    await wrapper.get('[role="dialog"]').get('input').setValue('-5')
    await flushPromises()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true }))
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)
    expect(post).toHaveBeenCalledTimes(1)
    wrapper.unmount()

    // 4. Price preview loading / error -> Enter blocked
    let rejectPreview!: (err: Error) => void
    post.mockReset()
    post.mockImplementationOnce(() => new Promise((_, reject) => {
      rejectPreview = reject
    }))
    routeQuery.value = { appointmentId: APPOINTMENT }
    stubApi()
    const wrapper2 = await mountChart('diagnosis')
    await openCrownPopup(wrapper2, 16)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true }))
    await flushPromises()
    expect(post).toHaveBeenCalledTimes(1)

    rejectPreview(new Error('preview failed'))
    await flushPromises()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', cancelable: true }))
    await flushPromises()
    expect(wrapper2.find('[role="dialog"]').exists()).toBe(true)
    expect(post).toHaveBeenCalledTimes(1)
    wrapper2.unmount()
  })

  it('remembers manually chosen professional for the same patient visit above appointment and user, and clears on patient switch, toggle off, or leaving chart', async () => {
    routeQuery.value = { appointmentId: APPOINTMENT }
    authUser.value = { id: PROF_B.id }
    stubApi({
      explicitAppointment: {
        id: APPOINTMENT,
        patient_id: PATIENT,
        professional_id: PROF_B.id,
        status: 'checked_in',
        start_time: todayIso()
      }
    })
    stubPreviewAndCreate('250.00')

    const wrapper = await mountChart('diagnosis', PATIENT)
    await openCrownPopup(wrapper, 16)

    // Initially prefilled from appointment (PROF_B)
    expect(wrapper.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBe(PROF_B.id)
    expect(wrapper.get('[role="dialog"]').text()).toContain('From the appointment')

    // Manually pick PROF_A and confirm
    wrapper.findComponent({ name: 'PerformedBySelect' }).vm.$emit('update:modelValue', PROF_A.id)
    await flushPromises()
    expect(wrapper.get('[role="dialog"]').text()).not.toContain('From the appointment')
    await recordButton(wrapper).trigger('click')
    await flushPromises()

    // Second treatment on the SAME patient: remembers PROF_A over appointment (PROF_B) and current user (PROF_B)
    await openCrownPopup(wrapper, 17, false)
    expect(wrapper.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBe(PROF_A.id)
    expect(wrapper.get('[role="dialog"]').text()).not.toContain('From the appointment')

    // Cancel popup and switch to PATIENT_2 -> must NOT carry over to PATIENT_2
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }))
    await flushPromises()
    await wrapper.setProps({ patientId: PATIENT_2 })
    await flushPromises()
    await openCrownPopup(wrapper, 26, false)
    // PATIENT_2 has no matching appointment (URL appointment belongs to PATIENT), so falls back to logged-in user PROF_B, NOT PROF_A
    expect(wrapper.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBe(PROF_B.id)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }))
    await flushPromises()

    // Switch BACK to PATIENT -> remembered choice must remain cleared (back to appointment PROF_B with "From the appointment")
    await wrapper.setProps({ patientId: PATIENT })
    await flushPromises()
    await openCrownPopup(wrapper, 18, false)
    expect(wrapper.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBe(PROF_B.id)
    expect(wrapper.get('[role="dialog"]').text()).toContain('From the appointment')

    // Pick PROF_A again, confirm, then toggle "Record as performed" OFF and back ON -> must clear
    wrapper.findComponent({ name: 'PerformedBySelect' }).vm.$emit('update:modelValue', PROF_A.id)
    await flushPromises()
    await recordButton(wrapper).trigger('click')
    await flushPromises()

    await wrapper.find('[data-testid="record-performed-toggle"]').trigger('click')
    await flushPromises()
    await openCrownPopup(wrapper, 15, true)
    expect(wrapper.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBe(PROF_B.id)
    expect(wrapper.get('[role="dialog"]').text()).toContain('From the appointment')

    // Pick PROF_A again, confirm, then unmount (leave patient chart) and remount -> must clear
    wrapper.findComponent({ name: 'PerformedBySelect' }).vm.$emit('update:modelValue', PROF_A.id)
    await flushPromises()
    await recordButton(wrapper).trigger('click')
    await flushPromises()
    wrapper.unmount()

    const remounted = await mountChart('diagnosis', PATIENT)
    await openCrownPopup(remounted, 14, true)
    expect(remounted.findComponent({ name: 'PerformedBySelect' }).props('modelValue')).toBe(PROF_B.id)
    expect(remounted.get('[role="dialog"]').text()).toContain('From the appointment')
    remounted.unmount()
  })

  it('cancels the confirmation without saving a treatment', async () => {
    post.mockResolvedValue({ data: { price: '250.00', catalog_names: { en: CROWN_TITLE } } })
    const wrapper = await mountChart('diagnosis')
    await openCrownPopup(wrapper, 16)

    const cancel = wrapper.get('[role="dialog"]').findAll('button').find(b => b.text() === 'Cancel')
    await cancel!.trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(post).toHaveBeenCalledTimes(1)
    expect(post.mock.calls[0]?.[0]).toMatch(/price-preview$/)
    wrapper.unmount()
  })

  it('hover preview in planning mode does not show "existing" even if recordPerformed was turned on', async () => {
    const wrapper = await mountChart('full')
    await wrapper.find('[data-testid="record-performed-toggle"]').trigger('click')
    await flushPromises()

    await wrapper.setProps({ mode: 'planning' })
    await flushPromises()

    const restTab = wrapper.findAll('button.category-tab').find(b => /Restorative|Restauradora/i.test(b.text()))
    await restTab!.trigger('click')
    await flushPromises()
    const crownBtn = wrapper.findAll('button.treatment-btn').find(b => b.text().includes('Synthetic crown'))
    await crownBtn!.trigger('click')
    await flushPromises()

    const pending = wrapper.findComponent(ToothQuadrantStub).props('pendingTreatment') as { type: string, status: string } | null
    expect(pending).toEqual({ type: 'crown', status: 'planned' })
    wrapper.unmount()
  })
})

it('hints once after explicitly planning a treatment in Diagnosis (#1658)', async () => {
  notify.mockClear()
  put.mockResolvedValue({ data: { id: 't1', status: 'planned', teeth: [] } })
  const wrapper = await mountChart('planning')
  const edit = async (data: Record<string, string>) => {
    wrapper.findComponent({ name: 'TreatmentEditModal' }).vm.$emit('update', 't1', data)
    await flushPromises()
  }
  const hints = () => notify.mock.calls.filter(([toast]) => toast.color === 'info')
  await edit({ status: 'planned' })
  await wrapper.setProps({ mode: 'diagnosis' })
  await edit({ notes: 'Updated' })
  expect(hints()).toHaveLength(0)
  await edit({ status: 'planned' })
  await edit({ status: 'planned' })
  expect(hints()).toHaveLength(1)
})
