import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ConsentCard from '../../module_layers/documents/frontend/components/consent/ConsentCard.vue'

const PRO_APPT = { id: 'pro-appt', email: 'appt@clinic.test', first_name: 'Ana', last_name: 'Cita', role: 'dentist' }
const PRO_PLAN = { id: 'pro-plan', email: 'plan@clinic.test', first_name: 'Luis', last_name: 'Plan', role: 'dentist' }
const PRO_ME = { id: 'pro-me', email: 'me@clinic.test', first_name: 'Elena', last_name: 'Actual', role: 'dentist' }

const mockState = vi.hoisted(() => ({
  canWriteDoc: true,
  canWritePatient: true,
  canReadAgenda: true,
  canReadPlans: true,
  currentUserId: 'recep-1',
  activeModules: [{ name: 'agenda' }, { name: 'treatment_plan' }, { name: 'documents' }] as Array<{ name: string }>,
  appointments: [] as Array<{ id: string, status: string, professional_id?: string | null }>,
  plans: [] as Array<{ id: string, status: string, assigned_professional_id?: string | null }>,
  missingVariables: [] as string[],
  unknownVariables: ['mystery_field'] as string[],
  professionals: [
    { id: 'pro-appt', email: 'appt@clinic.test', first_name: 'Ana', last_name: 'Cita', role: 'dentist' },
    { id: 'pro-plan', email: 'plan@clinic.test', first_name: 'Luis', last_name: 'Plan', role: 'dentist' },
    { id: 'pro-me', email: 'me@clinic.test', first_name: 'Elena', last_name: 'Actual', role: 'dentist' }
  ]
}))

const get = vi.fn(async (path: string) => {
  if (path.endsWith('/auth/professionals')) {
    return { data: mockState.professionals }
  }
  if (path.endsWith('/agenda/appointments')) {
    return { data: mockState.appointments }
  }
  if (path.includes('/treatment_plan/treatment-plans/patient/')) {
    return { data: mockState.plans }
  }
  if (path.endsWith('/consent-templates')) {
    return { data: [
      { id: 'tpl-active', title: 'Active template', body: 'Synthetic text', is_active: true },
      { id: 'tpl-legacy', title: 'Legacy payload template', body: 'Synthetic text' },
      { id: 'tpl-archived', title: 'Archived template', body: 'Synthetic text', is_active: false }
    ] }
  }
  if (path.endsWith('/signature-status')) {
    return { data: [
      { id: 'draft', signed: false, revoked: false, deletable: true },
      { id: 'edited', signed: false, revoked: false, deletable: false },
      { id: 'unsigned', signed: false },
      { id: 'signed', signed: true },
      { id: 'signed-draft', signed: true },
      { id: 'revoked', signed: true, revoked: true }
    ] }
  }
  return { data: [
    { id: 'draft', title: 'New draft', status: 'draft', content: {} },
    { id: 'edited', title: 'Edited preview', status: 'draft', content: {} },
    { id: 'unverified', title: 'Unverified draft', status: 'draft', content: {} },
    { id: 'unsigned', title: 'Unsigned preview', status: 'generated', content: { text: 'Original' } },
    { id: 'signed', title: 'Signed consent', status: 'generated', content: { text: 'Signed text' } },
    { id: 'signed-draft', title: 'Signed with draft status', status: 'draft', content: { text: 'Signed text' } },
    { id: 'revoked', title: 'Prior consent', status: 'generated', content: { text: 'Signed text' } }
  ] }
})
const patch = vi.fn(async () => ({}))
const del = vi.fn(async () => ({}))
const post = vi.fn(async (path: string) => {
  if (path === '/api/v1/documents/consents') {
    return {
      data: {
        id: 'created',
        missing_variables: [...mockState.missingVariables],
        ...(mockState.unknownVariables.length ? { unknown_variables: [...mockState.unknownVariables] } : {})
      }
    }
  }
  if (path.endsWith('/complete')) {
    return { data: { id: 'created', text: 'Completed text', missing_variables: [] } }
  }
  return { data: { url: 'https://clinic.example/p/consent#synthetic-token', qr_data_url: 'data:image/png;base64,c3ludGhldGlj' } }
})
const toastAdd = vi.hoisted(() => vi.fn())
mockNuxtImport('useToast', () => () => ({ add: toastAdd }))
mockNuxtImport('useApi', () => () => ({ get, patch, del, post, raw: vi.fn() }))
mockNuxtImport('useAuth', () => () => ({ user: computed(() => ({ id: mockState.currentUserId })) }))
mockNuxtImport('useClinic', () => () => ({ currentClinic: computed(() => ({ timezone: 'Europe/Madrid' })) }))
mockNuxtImport('useActiveModulesState', () => () => computed(() => mockState.activeModules))
mockNuxtImport('useModules', () => () => ({ ensureLoaded: vi.fn(async () => {}) }))
mockNuxtImport('usePermissions', () => () => ({
  can: (perm: string) => {
    if (perm === 'documents.write') return mockState.canWriteDoc
    if (perm === 'patients.write') return mockState.canWritePatient
    if (perm === 'agenda.appointments.read') return mockState.canReadAgenda
    if (perm === 'treatment_plan.plans.read') return mockState.canReadPlans
    return true
  }
}))

afterEach(() => {
  mockState.canWriteDoc = true
  mockState.canWritePatient = true
  mockState.canReadAgenda = true
  mockState.canReadPlans = true
  mockState.currentUserId = 'recep-1'
  mockState.activeModules = [{ name: 'agenda' }, { name: 'treatment_plan' }, { name: 'documents' }]
  mockState.appointments = []
  mockState.plans = []
  mockState.missingVariables = []
  mockState.unknownVariables = ['mystery_field']
  mockState.professionals = [PRO_APPT, PRO_PLAN, PRO_ME]
  get.mockClear()
  patch.mockClear()
  del.mockClear()
  post.mockClear()
  toastAdd.mockClear()
})

describe('consent patient card', () => {
  it('confirms deletion only for eligible drafts and refreshes the list', async () => {
    const wrapper = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    try {
      await flushPromises()
      const buttons = wrapper.findAll('button').filter(button => /^(Delete|Eliminar|documents\.consent\.deleteConsent)$/.test(button.text()))
      expect(buttons).toHaveLength(1)
      expect(buttons[0]!.element.closest('li')?.textContent).toContain('New draft')
      await buttons[0]!.trigger('click')
      expect(confirm).toHaveBeenCalledOnce()
      expect(del).not.toHaveBeenCalled()
      get.mockClear()
      await buttons[0]!.trigger('click')
      await flushPromises()
      expect(del).toHaveBeenCalledWith('/api/v1/documents/consents/draft', { errorToast: false })
      expect(get).toHaveBeenCalledWith('/api/v1/documents', expect.anything())
    } finally {
      confirm.mockRestore()
      wrapper.unmount()
    }
  })

  it('allows editing or archiving an unsigned preview but protects a signed consent', async () => {
    const wrapper = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      const rows = wrapper.findAll('li')
      const unsigned = rows.find(row => row.text().includes('Unsigned preview'))!
      const signed = rows.find(row => row.text().includes('Signed consent'))!
      expect(unsigned.text()).toMatch(/Edit consent|documents\.consent\.editConsent/)
      expect(unsigned.text()).toMatch(/Archive|documents\.consent\.archiveConsent/)
      expect(unsigned.text()).toMatch(/Generate preview|documents\.consent\.generatePreview/)
      expect(signed.text()).not.toMatch(/Edit consent|documents\.consent\.editConsent/)
      expect(signed.text()).not.toMatch(/Archive|documents\.consent\.archiveConsent/)
      expect(signed.text()).toMatch(/Download signed PDF|documents\.consent\.download/)
      const revoked = rows.find(row => row.text().includes('Prior consent'))!
      expect(revoked.text()).toMatch(/Revoked|documents\.consent\.revoked/)
      expect(revoked.findAll('button').some(button => /^(Create revocation link|documents\.consent\.revoke)$/.test(button.text()))).toBe(false)
      expect(revoked.text()).toMatch(/Download revocation|documents\.consent\.downloadRevocation/)
      expect(signed.text()).not.toMatch(/Download revocation|documents\.consent\.downloadRevocation/)
      await unsigned.findAll('button').find(button => /New signing link|documents\.consent\.signLink/.test(button.text()))!.trigger('click')
      await flushPromises()
      expect(post).toHaveBeenCalledWith('/api/v1/documents/consents/unsigned/links?purpose=sign', {})
      expect(document.querySelector('img[src="data:image/png;base64,c3ludGhldGlj"]')).not.toBeNull()
      const copy = vi.fn(async () => {})
      const originalClipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard')
      Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: copy } })
      try {
        const copyButton = Array.from(document.querySelectorAll('button')).find(button => /Copy link|Copiar enlace|documents\.consent\.copy/.test(button.textContent || ''))!
        copyButton.click()
        await flushPromises()
        expect(copy).toHaveBeenCalledWith('https://clinic.example/p/consent#synthetic-token')
      } finally {
        if (originalClipboard) Object.defineProperty(navigator, 'clipboard', originalClipboard)
        else Reflect.deleteProperty(navigator, 'clipboard')
      }
      const signedDraft = rows.find(row => row.text().includes('Signed with draft status'))!
      expect(signedDraft.text()).not.toMatch(/Edit consent|documents\.consent\.editConsent/)
      expect(signedDraft.text()).not.toMatch(/Archive|documents\.consent\.archiveConsent/)
      await unsigned.findAll('button').find(button => /Edit consent|documents\.consent\.editConsent/.test(button.text()))!.trigger('click')
      await unsigned.get('input').setValue('Updated title')
      await unsigned.get('textarea').setValue('Updated text')
      await unsigned.findAll('button').find(button => /^(Save|common\.save)$/.test(button.text()))!.trigger('click')
      await flushPromises()
      expect(patch).toHaveBeenCalledWith('/api/v1/documents/unsigned', {
        title: 'Updated title', content: { text: 'Updated text' }
      })
      const refreshed = wrapper.findAll('li').find(row => row.text().includes('Unsigned preview'))!
      await refreshed.findAll('button').find(button => /Archive|documents\.consent\.archiveConsent/.test(button.text()))!.trigger('click')
      await flushPromises()
      expect(del).toHaveBeenCalledWith('/api/v1/documents/unsigned')
    } finally { wrapper.unmount() }
  })

  it('keeps the template select but manages templates in Settings, not in the card', async () => {
    const wrapper = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      expect(wrapper.text()).toMatch(/Clinic template|documents\.consent\.template/)
      expect(wrapper.find('details').exists()).toBe(false)
      expect(wrapper.text()).not.toMatch(/Save template|documents\.consent\.saveTemplate/)
      expect(wrapper.text()).not.toMatch(/Edit template|documents\.consent\.editTemplate/)
      const link = wrapper.find('a[href="/settings/clinical/consent-templates"]')
      expect(link.exists()).toBe(true)
      expect(post).not.toHaveBeenCalledWith('/api/v1/documents/consent-templates', expect.anything())
    } finally { wrapper.unmount() }
  })

  it('requires a practitioner and defaults in order: today appointment -> active plan -> current user -> empty', async () => {
    // (d) Receptionist, no today appointment, no active plan -> empty & create stays disabled.
    const wEmpty = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      const selects = wEmpty.findAllComponents({ name: 'USelect' })
      selects[0]!.vm.$emit('update:modelValue', 'tpl-active')
      await flushPromises()
      expect(wEmpty.get('[data-testid="consent-create-button"]').attributes('disabled')).toBeDefined()
      expect(wEmpty.find('[data-testid="consent-professional-source"]').exists()).toBe(false)
    } finally { wEmpty.unmount() }

    // (c) Current user is a practitioner, no appointment/plan -> picks current user.
    mockState.currentUserId = PRO_ME.id
    const wUser = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      expect(wUser.find('[data-testid="consent-professional-source"]').text()).toMatch(/practitioner account|usuario profesional|defaultFromCurrentUser/)
    } finally { wUser.unmount() }

    // (b) Active treatment plan wins over current user.
    mockState.plans = [{ id: 'plan-1', status: 'active', assigned_professional_id: PRO_PLAN.id }]
    const wPlan = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      expect(wPlan.find('[data-testid="consent-professional-source"]').text()).toMatch(/treatment plan|plan de tratamiento|defaultFromTreatmentPlan/)
    } finally { wPlan.unmount() }

    // (a) Today's non-cancelled appointment wins over plan (cancelled appointment is skipped).
    mockState.appointments = [
      { id: 'apt-cancelled', status: 'cancelled', professional_id: PRO_ME.id },
      { id: 'apt-today', status: 'confirmed', professional_id: PRO_APPT.id }
    ]
    const wAppt = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      expect(wAppt.find('[data-testid="consent-professional-source"]').text()).toMatch(/today's appointment|cita de hoy|defaultFromTodayAppointment/)
      wAppt.findAllComponents({ name: 'USelect' })[0]!.vm.$emit('update:modelValue', 'tpl-active')
      await flushPromises()
      await wAppt.get('[data-testid="consent-create-button"]').trigger('click')
      await flushPromises()
      expect(post).toHaveBeenCalledWith('/api/v1/documents/consents', {
        patient_id: 'patient',
        template_id: 'tpl-active',
        professional_id: PRO_APPT.id
      })
      expect(toastAdd).toHaveBeenCalledWith(expect.objectContaining({
        color: 'warning',
        title: expect.stringMatching(/mystery_field|^documents\.consent\.unknownVariables$/)
      }))
    } finally { wAppt.unmount() }
  })

  it('shows Before signing panel when variables are missing and generates QR only after continuing', async () => {
    mockState.appointments = [{ id: 'apt-1', status: 'scheduled', professional_id: PRO_APPT.id }]
    mockState.missingVariables = ['patient_id_document', 'professional_license']
    mockState.unknownVariables = []

    const wrapper = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      wrapper.findAllComponents({ name: 'USelect' })[0]!.vm.$emit('update:modelValue', 'tpl-active')
      await flushPromises()
      await wrapper.get('[data-testid="consent-create-button"]').trigger('click')
      await flushPromises()

      // Draft was created, but NO signing link yet!
      expect(post).toHaveBeenCalledTimes(1)
      expect(post).toHaveBeenCalledWith('/api/v1/documents/consents', {
        patient_id: 'patient',
        template_id: 'tpl-active',
        professional_id: PRO_APPT.id
      })
      expect(wrapper.find('[data-testid="consent-readiness-panel"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="missing-input-patient_id_document"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="missing-input-professional_license"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="missing-input-patient_phone"]').exists()).toBe(false)
      expect(wrapper.find('[data-testid="consent-save-to-patient"]').exists()).toBe(true)

      // Fill missing fields and continue -> calls /complete and ONLY THEN /links.
      await wrapper.get('[data-testid="missing-input-patient_id_document"]').setValue('12345678Z')
      await wrapper.get('[data-testid="missing-input-professional_license"]').setValue('28/00001')
      await flushPromises()
      await wrapper.get('[data-testid="consent-complete-continue"]').trigger('click')
      await flushPromises()

      expect(post).toHaveBeenNthCalledWith(2, '/api/v1/documents/consents/created/complete', {
        overrides: { patient_id_document: '12345678Z', professional_license: '28/00001' },
        save_to_patient: true
      })
      expect(post).toHaveBeenNthCalledWith(3, '/api/v1/documents/consents/created/links?purpose=sign', {})
      expect(wrapper.find('[data-testid="consent-readiness-panel"]').exists()).toBe(false)
    } finally { wrapper.unmount() }
  })

  it('allows Continue without completing and displays blanks notice before generating QR', async () => {
    mockState.appointments = [{ id: 'apt-1', status: 'scheduled', professional_id: PRO_APPT.id }]
    mockState.missingVariables = ['patient_id_document']
    mockState.unknownVariables = []

    const wrapper = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      wrapper.findAllComponents({ name: 'USelect' })[0]!.vm.$emit('update:modelValue', 'tpl-active')
      await flushPromises()
      await wrapper.get('[data-testid="consent-create-button"]').trigger('click')
      await flushPromises()

      expect(post).toHaveBeenCalledTimes(1)
      await wrapper.get('[data-testid="consent-skip-missing"]').trigger('click')
      await flushPromises()

      expect(post).toHaveBeenCalledTimes(2)
      expect(post).toHaveBeenLastCalledWith('/api/v1/documents/consents/created/links?purpose=sign', {})
      expect(wrapper.find('[data-testid="consent-blanks-notice"]').exists()).toBe(true)
    } finally { wrapper.unmount() }
  })

  it('offers only active templates in the select', async () => {
    const wrapper = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      const items = wrapper.findAllComponents({ name: 'USelect' })[0]!.props('items') as Array<{ label: string }>
      expect(items.map(item => item.label)).toEqual(['Active template', 'Legacy payload template'])
      expect(get).toHaveBeenCalledWith('/api/v1/documents/consent-templates')
    } finally { wrapper.unmount() }
  })

  it('hides the Settings link from users without documents.write', async () => {
    mockState.canWriteDoc = false
    const wrapper = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      expect(wrapper.find('a[href="/settings/clinical/consent-templates"]').exists()).toBe(false)
      expect(wrapper.text()).not.toMatch(/Delete|Eliminar|documents\.consent\.deleteConsent/)
      expect(wrapper.text()).toMatch(/Clinic template|documents\.consent\.template/)
    } finally { wrapper.unmount() }
  })
})
