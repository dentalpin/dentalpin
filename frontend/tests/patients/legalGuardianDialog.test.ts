import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import LegalGuardianForm from '../../../backend/app/modules/patients_clinical/frontend/components/patient/LegalGuardianForm.vue'
import PatientSectionEditModal from '../../../backend/app/modules/patients/frontend/components/patient/PatientSectionEditModal.vue'

const put = vi.fn()
const del = vi.fn()
const get = vi.fn()
const toast = vi.fn()
mockNuxtImport('useApi', () => () => ({ get, put, del }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useToast', () => () => ({ add: toast }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))

const stored = { name: 'Marta Demo Ejemplo', phone: '600000000', relationship: 'parent' }
const endpoint = '/api/v1/patients_clinical/patients/child-demo/legal-guardian'

async function openDialog(guardian?: typeof stored) {
  const wrapper = await mountSuspended(PatientSectionEditModal, {
    props: { open: true, section: 'guardian', patient: { id: 'child-demo', legal_guardian: guardian } } as never,
    attachTo: document.body,
    global: {
      components: { LegalGuardianForm },
      stubs: { UModal: { template: '<div><slot name="content" /></div>' } }
    }
  })
  const field = (name: string) => wrapper.get<HTMLInputElement>('[data-test="guardian-' + name + '"]')
  const save = () => wrapper.findAll('button').find(button => button.text() === 'common.save')!
  const submit = async () => {
    await save().trigger('click')
    await flushPromises()
  }
  return { wrapper, field, save, submit }
}

afterEach(() => {
  vi.useRealTimers()
  vi.resetAllMocks()
  document.body.replaceChildren()
})

describe('Legal guardian dialog', () => {
  it.each(['empty', 'blank form', 'unchanged'])('closes %s without writing or reporting success', async (state) => {
    const { wrapper, field, submit } = await openDialog(state === 'unchanged' ? stored : undefined)
    if (state === 'blank form') await field('add').trigger('click')
    await submit()
    expect(wrapper.emitted('update:open')).toEqual([[false]])
    expect(wrapper.emitted('save')).toBeUndefined()
    expect(put).not.toHaveBeenCalled()
    expect(del).not.toHaveBeenCalled()
    expect(toast).not.toHaveBeenCalled()
  })

  it('disables invalid drafts, displays errors and saves only corrected data', async () => {
    const { wrapper, field, save, submit } = await openDialog()
    await field('add').trigger('click')
    await field('name').setValue(' ')
    await field('email').setValue('ana@correo')
    await field('review').trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(field('name').element)
    expect(save().attributes('aria-disabled')).toBe('true')
    expect(save().attributes('disabled')).toBeDefined()
    for (const key of ['nameRequired', 'phoneRequired', 'email']) {
      expect(wrapper.text()).toContain('patients.legalGuardian.errors.' + key)
    }
    await submit()
    expect(put).not.toHaveBeenCalled()
    await field('name').setValue(stored.name)
    await field('phone').setValue(stored.phone)
    expect(save().attributes('aria-disabled')).toBe('true')
    await field('email').setValue('')
    expect(save().attributes('aria-disabled')).toBe('false')
    await submit()
    expect(put).toHaveBeenCalledWith(endpoint, expect.objectContaining(stored), { errorToast: false })
  })

  it('keeps an incomplete edit and the draft across search without deleting', async () => {
    const { wrapper, field, submit } = await openDialog(stored)
    await field('phone').setValue('')
    await field('search').trigger('click')
    await field('back').trigger('click')
    expect(field('name').element.value).toBe(stored.name)
    expect(field('phone').element.value).toBe('')
    await submit()
    expect(wrapper.emitted('save')).toBeUndefined()
    expect(put).not.toHaveBeenCalled()
    expect(del).not.toHaveBeenCalled()
  })

  it('starts a new guardian blank instead of mixing two people', async () => {
    const { field } = await openDialog(stored)
    await field('search').trigger('click')
    await field('add').trigger('click')
    for (const name of ['name', 'dni', 'phone', 'email']) expect(field(name).element.value).toBe('')
  })

  it('deletes only after explicit confirmation', async () => {
    const { wrapper, field } = await openDialog(stored)
    await field('remove').trigger('click')
    expect(del).not.toHaveBeenCalled()
    await wrapper.get('[role="alertdialog"] button').trigger('click')
    expect(del).not.toHaveBeenCalled()
    await field('remove').trigger('click')
    await field('confirm-remove').trigger('click')
    await flushPromises()
    expect(del).toHaveBeenCalledExactlyOnceWith(endpoint, { errorToast: false })
    expect(wrapper.emitted('update:open')).toEqual([[false]])
  })

  it('focuses the first rejected field, preserves the draft and handles unknown fields', async () => {
    const { wrapper, field, submit, save } = await openDialog(stored)
    await field('email').setValue('ana@ejemplo.invalid')
    put.mockRejectedValueOnce({
      statusCode: 422,
      data: { detail: [{ loc: ['body', 'email'] }, { loc: ['body', 'phone'] }, { loc: ['body', 'other'] }] }
    })
    await submit()
    expect(wrapper.text()).toContain('patients.legalGuardian.errors.general')
    expect(document.activeElement).toBe(field('phone').element)
    expect(field('email').element.value).toBe('ana@ejemplo.invalid')
    expect(save().attributes('aria-disabled')).toBe('true')
    expect(wrapper.emitted('save')).toBeUndefined()
    expect(toast).not.toHaveBeenCalled()
    await field('phone').setValue('600000001')
    expect(save().attributes('aria-disabled')).toBe('true')
    await field('email').setValue('')
    expect(save().attributes('aria-disabled')).toBe('false')
  })

  it('requires a phone for a copied contact', async () => {
    vi.useFakeTimers()
    const { wrapper, field, save } = await openDialog()
    const candidate = { name: 'María Demo Ejemplo', source: 'patient', source_id: 'adult-demo', phone: null }
    get.mockResolvedValueOnce({ data: [candidate] }).mockResolvedValueOnce({ data: candidate })
    await field('lookup-input').setValue('María')
    await vi.advanceTimersByTimeAsync(250)
    await wrapper.get('[role="option"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('patients.legalGuardian.missingPhone')
    expect(field('phone').element.value).toBe('')
    expect(field('phone').attributes('aria-invalid')).toBe('true')
    expect(save().attributes('aria-disabled')).toBe('true')
    await field('phone').setValue(stored.phone)
    expect(wrapper.text()).not.toContain('patients.legalGuardian.missingPhone')
    expect(save().attributes('aria-disabled')).toBe('false')
  })

  it.each(['533894444', '00000000'])('handles a search without results for %s', async (query) => {
    vi.useFakeTimers()
    const { wrapper, field } = await openDialog()
    get.mockResolvedValueOnce({ data: [] })
    await field('lookup-input').setValue(query)
    await vi.advanceTimersByTimeAsync(250)
    expect(wrapper.find('[data-test="guardian-add"]').exists()).toBe(false)
    await field('prefill').trigger('click')
    expect(field('phone').element.value).toBe('')
    expect(field('dni').element.value).toBe(query.length === 8 ? query : '')
    if (query.length === 8) expect(wrapper.text()).toContain('patients.legalGuardian.incompleteDni')
  })
})
