import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import DocumentCreateModal from '../../module_layers/documents/frontend/components/DocumentCreateModal.vue'

const {
  get,
  post,
  patch,
  generate,
  mockPermissions,
  mockProfessionals
} = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(async () => ({ data: { id: 'doc-new' } })),
  patch: vi.fn(async () => ({ data: { id: 'doc-upd' } })),
  generate: vi.fn(async () => ({ data: { id: 'doc-new', status: 'generated' } })),
  mockPermissions: { value: new Set<string>(['documents.read', 'documents.write']) },
  mockProfessionals: [
    {
      id: 'pro-with-lic',
      email: 'dra@ejemplo.invalid',
      first_name: 'Laura',
      last_name: 'Demo',
      role: 'dentist',
      professional_id: '28/00000'
    },
    {
      id: 'pro-no-lic',
      email: 'sincol@ejemplo.invalid',
      first_name: 'Carlos',
      last_name: 'SinCol',
      role: 'dentist',
      professional_id: null
    }
  ]
}))

mockNuxtImport('useApi', () => () => ({ get, post, patch, put: vi.fn(), del: vi.fn(), raw: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({
  can: (perm: string) => mockPermissions.value.has(perm)
}))
mockNuxtImport('useAuth', () => () => ({
  user: ref({
    id: 'pro-with-lic',
    email: 'dra@ejemplo.invalid',
    first_name: 'Laura',
    last_name: 'Demo',
    professional_id: '28/00000'
  })
}))
mockNuxtImport('useClinic', () => () => ({
  currentClinic: ref({
    id: 'clinic-1',
    name: 'Clínica Demo',
    timezone: 'Europe/Madrid',
    phone: '900 000 000',
    email: 'info@ejemplo.invalid'
  })
}))

vi.mock('#module-layers/documents/frontend/composables/useManagedDocuments', () => ({
  useManagedDocuments: () => ({
    createDocument: (data: unknown) => post('/api/v1/documents', data),
    updateDocument: (id: string, data: unknown) => patch(`/api/v1/documents/${id}`, data),
    generateDocument: (id: string, locale: string) => generate(id, locale)
  })
}))

interface ModalVm {
  form: {
    patient_id: string
    document_type: string
    title: string
    content: {
      treatment: string
      tooth: string
      reason: string
      in_orthodontics: boolean
      body: string
      items: Array<{ date: string, treatment: string, tooth: string }>
      doctor_id: string | null
      doctor_name: string
      doctor_license: string
      reviewed: boolean
      date: string
      time_from: string
      time_to: string
      attended_by: 'patient' | 'companion'
      companion_name: string
      companion_relationship: string
    }
  }
  bodyEdited: boolean
  onBodyInput: (val: string) => void
  restoreSuggestedBody: () => void
  selectedPatient: { id: string, label: string, displayName?: string } | undefined
  selectedProfessionalId: string
  documentTypeOptions: Array<{ label: string, value: string }>
  canGeneratePdf: boolean
  missingLicenseWarning: boolean
  addSummaryItem: () => void
  removeSummaryItem: (idx: number) => void
  submit: () => Promise<void>
  submitAndGenerate: () => Promise<void>
}

beforeEach(() => {
  mockPermissions.value = new Set(['documents.read', 'documents.write'])
  post.mockClear()
  patch.mockClear()
  generate.mockClear()
  get.mockReset()
  get.mockImplementation(async (url: string) => {
    if (url.includes('/api/v1/auth/professionals')) {
      return { data: mockProfessionals, total: mockProfessionals.length, page: 1, page_size: 20 }
    }
    return { data: [] }
  })
})

describe('DocumentCreateModal — GO patient reports & attendance certificate', () => {
  it('gates PDF generation on reviewed checkbox and warns when practitioner license is missing', async () => {
    const wrapper = await mountSuspended(DocumentCreateModal, {
      props: { open: true, document: null }
    })
    const vm = wrapper.vm as unknown as ModalVm
    vm.form.document_type = 'treatment_report'
    await flushPromises()

    vm.selectedPatient = { id: 'pat-1', label: 'Demo, Marta', displayName: 'Marta Demo' }
    vm.form.title = 'Informe de necesidad de tratamiento'
    vm.form.content.treatment = 'Exodoncia'
    vm.form.content.tooth = '3.6'
    vm.form.content.in_orthodontics = true
    await flushPromises()

    // Same sentence as the PDF: valid for any catalog name, no article.
    expect((vm as unknown as { previewTreatmentReportBody: string }).previewTreatmentReportBody).toMatch(
      /(necesita el siguiente tratamiento: exodoncia \(pieza 3\.6\)|requires the following treatment: exodoncia \(tooth 3\.6\))/
    )

    // Unreviewed -> Generate PDF is disabled
    expect(vm.form.content.reviewed).toBe(false)
    expect(vm.canGeneratePdf).toBe(false)

    // Switch to practitioner without license -> warning shows
    vm.selectedProfessionalId = 'pro-no-lic'
    await flushPromises()
    expect(vm.missingLicenseWarning).toBe(true)

    // Switch back to practitioner with license -> warning clears
    vm.selectedProfessionalId = 'pro-with-lic'
    await flushPromises()
    expect(vm.missingLicenseWarning).toBe(false)
    expect(vm.form.content.doctor_license).toBe('28/00000')

    // Check reviewed -> Generate PDF enabled and calls create + generate
    vm.form.content.reviewed = true
    await flushPromises()
    expect(vm.canGeneratePdf).toBe(true)

    await vm.submitAndGenerate()
    await flushPromises()
    expect(post).toHaveBeenCalledWith(
      '/api/v1/documents',
      expect.objectContaining({
        document_type: 'treatment_report',
        content: expect.objectContaining({
          treatment: 'Exodoncia',
          tooth: '3.6',
          in_orthodontics: true,
          doctor_license: '28/00000',
          reviewed: true
        })
      })
    )
    expect(generate).toHaveBeenCalledWith('doc-new', expect.any(String))
  })

  it('supports adding and removing lines in treatment_summary and requires review', async () => {
    const wrapper = await mountSuspended(DocumentCreateModal, {
      props: { open: true, document: null }
    })
    const vm = wrapper.vm as unknown as ModalVm
    vm.form.document_type = 'treatment_summary'
    await flushPromises()

    vm.selectedPatient = { id: 'pat-1', label: 'Demo, Marta', displayName: 'Marta Demo' }
    vm.addSummaryItem()
    vm.form.content.items[0]!.treatment = 'Obturación'
    vm.form.content.items[0]!.tooth = '2.4'
    vm.addSummaryItem()
    vm.removeSummaryItem(1)
    await flushPromises()

    expect(vm.form.content.items).toHaveLength(1)
    expect(vm.canGeneratePdf).toBe(false)

    vm.form.content.reviewed = true
    await flushPromises()
    expect(vm.canGeneratePdf).toBe(true)
  })

  it('restricts attendance-only user to attendance_certificate and sends zero clinical fields', async () => {
    mockPermissions.value = new Set(['documents.attendance.write'])

    const wrapper = await mountSuspended(DocumentCreateModal, {
      props: { open: true, document: null }
    })
    const vm = wrapper.vm as unknown as ModalVm
    await flushPromises()

    expect(vm.form.document_type).toBe('attendance_certificate')
    expect(vm.documentTypeOptions).toHaveLength(1)
    expect(vm.documentTypeOptions[0]!.value).toBe('attendance_certificate')

    vm.selectedPatient = { id: 'pat-1', label: 'Demo, Marta', displayName: 'Marta Demo' }
    vm.form.content.date = '2026-12-30'
    vm.form.content.time_from = '10:04'
    vm.form.content.time_to = '10:52'
    vm.form.content.attended_by = 'companion'
    vm.form.content.companion_name = 'Madre Demo Ejemplo'
    vm.form.content.companion_relationship = 'madre'
    await flushPromises()

    expect(vm.canGeneratePdf).toBe(true)

    await vm.submitAndGenerate()
    await flushPromises()

    const sentPayload = (post.mock.calls[0]?.[1] as { content: Record<string, unknown> })?.content
    expect(sentPayload).toEqual({
      addressee: '',
      date: '2026-12-30',
      time_from: '10:04',
      time_to: '10:52',
      attended_by: 'companion',
      body: expect.stringContaining('Madre Demo Ejemplo'),
      companion_name: 'Madre Demo Ejemplo',
      companion_relationship: 'madre'
    })
    expect(sentPayload).not.toHaveProperty('diagnosis')
    expect(sentPayload).not.toHaveProperty('treatment')
    expect(sentPayload).not.toHaveProperty('reason')
    expect(sentPayload).not.toHaveProperty('extra')
    expect(generate).toHaveBeenCalledWith('doc-new', expect.any(String))
  })

  it('proposes an editable body, stops overwriting once edited, restores on demand and sends it', async () => {
    const wrapper = await mountSuspended(DocumentCreateModal, {
      props: { open: true, document: null }
    })
    const vm = wrapper.vm as unknown as ModalVm
    vm.form.document_type = 'treatment_report'
    await flushPromises()
    vm.selectedPatient = { id: 'pat-1', label: 'Demo, Marta', displayName: 'Marta Demo' }
    vm.form.title = 'Informe'
    vm.form.content.treatment = 'Exodoncia'
    vm.form.content.tooth = '3.6'
    await flushPromises()

    expect(vm.bodyEdited).toBe(false)
    expect(vm.form.content.body).toContain('Marta Demo requires the following treatment: exodoncia (tooth 3.6)')
    expect(vm.form.content.body).toContain('This document is issued')

    vm.onBodyInput('Texto propio del doctor.')
    vm.form.content.tooth = '4.6'
    await flushPromises()
    expect(vm.bodyEdited).toBe(true)
    expect(vm.form.content.body).toBe('Texto propio del doctor.')

    await vm.submit()
    await flushPromises()
    const sent = (post.mock.calls[0]?.[1] as { content: Record<string, unknown> }).content
    expect(sent.body).toBe('Texto propio del doctor.')

    vm.restoreSuggestedBody()
    await flushPromises()
    expect(vm.bodyEdited).toBe(false)
    expect(vm.form.content.body).toContain('tooth 4.6')
  })

  it('treats an existing document body as edited when reopened', async () => {
    const wrapper = await mountSuspended(DocumentCreateModal, {
      props: {
        open: true,
        document: {
          id: 'doc-1',
          patient_id: 'pat-1',
          document_type: 'treatment_summary',
          title: 'Resumen',
          status: 'draft',
          content: { items: [], body: 'Texto guardado' }
        } as never
      }
    })
    await flushPromises()
    const vm = wrapper.vm as unknown as ModalVm
    expect(vm.bodyEdited).toBe(true)
    expect(vm.form.content.body).toBe('Texto guardado')
  })
})
