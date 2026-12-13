import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ConsentCard from '../../module_layers/documents/frontend/components/consent/ConsentCard.vue'

const get = vi.fn(async (path: string) => {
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
const post = vi.fn(async (path: string) => path === '/api/v1/documents/consents'
  ? { data: { id: 'created', unknown_variables: ['mystery_field'] } }
  : { data: { url: 'https://clinic.example/p/consent#synthetic-token', qr_data_url: 'data:image/png;base64,c3ludGhldGlj' } })
const toastAdd = vi.hoisted(() => vi.fn())
mockNuxtImport('useToast', () => () => ({ add: toastAdd }))
mockNuxtImport('useApi', () => () => ({ get, patch, del, post, raw: vi.fn() }))
const canWrite = vi.hoisted(() => ({ value: true }))
mockNuxtImport('usePermissions', () => () => ({ can: () => canWrite.value }))

afterEach(() => {
  canWrite.value = true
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
      // The select (needed to sign) stays; the inline create/edit form is gone.
      expect(wrapper.text()).toMatch(/Clinic template|documents\.consent\.template/)
      expect(wrapper.find('details').exists()).toBe(false)
      expect(wrapper.text()).not.toMatch(/Save template|documents\.consent\.saveTemplate/)
      expect(wrapper.text()).not.toMatch(/Edit template|documents\.consent\.editTemplate/)
      const link = wrapper.find('a[href="/settings/clinical/consent-templates"]')
      expect(link.exists()).toBe(true)
      // The card no longer writes templates.
      expect(post).not.toHaveBeenCalledWith('/api/v1/documents/consent-templates', expect.anything())
    } finally { wrapper.unmount() }
  })

  it('warns about unknown template variables returned when a consent is created', async () => {
    const wrapper = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      wrapper.findComponent({ name: 'USelect' }).vm.$emit('update:modelValue', 'tpl-active')
      await flushPromises()
      const create = wrapper.findAll('button').find(button => /^(Create and get link|Crear y obtener enlace|documents\.consent\.create)$/.test(button.text()))!
      await create.trigger('click')
      await flushPromises()
      expect(post).toHaveBeenCalledWith('/api/v1/documents/consents', { patient_id: 'patient', template_id: 'tpl-active' })
      // Like the other assertions in this file, accept the raw i18n key: in CI the
      // module messages may not be loaded, and then t() returns the key without
      // interpolating the names.
      expect(toastAdd).toHaveBeenCalledWith(expect.objectContaining({
        color: 'warning',
        title: expect.stringMatching(/mystery_field|^documents\.consent\.unknownVariables$/)
      }))
    } finally { wrapper.unmount() }
  })

  it('offers only active templates in the select', async () => {
    const wrapper = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      const items = wrapper.findComponent({ name: 'USelect' }).props('items') as Array<{ label: string }>
      expect(items.map(item => item.label)).toEqual(['Active template', 'Legacy payload template'])
      // The card asks for the default (active-only) list, never for archived ones.
      expect(get).toHaveBeenCalledWith('/api/v1/documents/consent-templates')
    } finally { wrapper.unmount() }
  })

  it('hides the Settings link from users without documents.write', async () => {
    canWrite.value = false
    const wrapper = await mountSuspended(ConsentCard, { props: { ctx: { patient: { id: 'patient' } } } })
    await flushPromises()
    try {
      expect(wrapper.find('a[href="/settings/clinical/consent-templates"]').exists()).toBe(false)
      expect(wrapper.text()).not.toMatch(/Delete|Eliminar|documents\.consent\.deleteConsent/)
      expect(wrapper.text()).toMatch(/Clinic template|documents\.consent\.template/)
    } finally { wrapper.unmount() }
  })
})
