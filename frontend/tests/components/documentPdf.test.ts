import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import PdfPreviewModal from '~~/app/components/shared/PdfPreviewModal.vue'
import ManualWhatsAppPdf from '#module-layers/whatsapp_manual/frontend/components/ManualWhatsAppPdf.vue'

const { raw, post, add } = vi.hoisted(() => ({ raw: vi.fn(), post: vi.fn(), add: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ raw, post }))
mockNuxtImport('useToast', () => () => ({ add }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('es') }))

const global = {
  stubs: {
    UModal: { template: '<div><slot name="body" /><slot name="footer" /></div>' },
    UButton: { template: '<button />' }
  }
}

const row = {
  id: 'draft', phone: 'synthetic', text: 'PDF', budget_id: 'quote',
  patient_name: null, appointment_start_at: null, created_at: ''
}

describe('Document PDFs', () => {
  beforeEach(() => {
    raw.mockResolvedValue({ ok: true, blob: async () => new Blob(['%PDF-test'], { type: 'application/pdf' }) })
    post.mockResolvedValue({ data: 'https://wa.me/example?text=PDF' })
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:pdf')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  })
  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    vi.clearAllMocks()
  })

  it.each(['invoice', 'budget'] as const)('uses the %s preview only for drafts and releases both URLs', async (kind) => {
    const w = mount(PdfPreviewModal, { props: { kind, id: 'id', draft: true, open: true }, global })
    await flushPromises()
    const base = kind === 'invoice' ? 'billing/invoices' : 'budget/budgets'
    expect(raw.mock.calls[0]?.[0]).toBe(`/api/v1/${base}/id/pdf/preview?locale=es`)
    expect(w.get('iframe').attributes('src')).toBe('blob:pdf')
    await w.setProps({ open: false })
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:pdf')
    await w.setProps({ draft: false, open: true })
    await flushPromises()
    expect(raw.mock.calls[1]?.[0]).toBe(`/api/v1/${base}/id/pdf?locale=es`)
    w.unmount()
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2)
  })

  it('does not expose failed or cancelled requests', async () => {
    raw.mockResolvedValueOnce({ ok: false })
    const w = mount(PdfPreviewModal, { props: { kind: 'budget', id: 'id', draft: true, open: true }, global })
    await flushPromises()
    expect(w.emitted('update:open')).toEqual([[false]])
    expect(add).toHaveBeenCalledOnce()
    expect(URL.createObjectURL).not.toHaveBeenCalled()
    w.unmount()
  })

  it('preloads, rechecks permission and only shares an authorized file', async () => {
    const share = vi.fn()
    vi.stubGlobal('navigator', { canShare: () => true, share })
    post.mockRejectedValueOnce(new Error('withdrawn'))
    for (const allowed of [false, true]) {
      const w = mount(ManualWhatsAppPdf, { props: { row }, global })
      await flushPromises()
      expect(raw).toHaveBeenCalledWith('/api/v1/budget/budgets/quote/pdf?locale=es', expect.anything())
      expect(share).not.toHaveBeenCalled()
      await w.findAll('button')[1]!.trigger('click')
      await flushPromises()
      expect(post.mock.calls[0]?.[0]).toBe('/api/v1/whatsapp_manual/tray/draft/open')
      expect(share).toHaveBeenCalledTimes(allowed ? 1 : 0)
      w.unmount()
    }
    expect(share).toHaveBeenCalledWith({ files: [expect.objectContaining({ type: 'application/pdf' })], text: 'PDF' })
  })

  it('downloads and opens only the authorized chat without file sharing', async () => {
    vi.stubGlobal('navigator', { canShare: () => false })
    const replace = vi.fn()
    vi.spyOn(window, 'open').mockReturnValue({ location: { replace } } as unknown as Window)
    const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const w = mount(ManualWhatsAppPdf, { props: { row }, global })
    await flushPromises()
    expect(download).not.toHaveBeenCalled()
    await w.findAll('button')[1]!.trigger('click')
    await flushPromises()
    expect(download).toHaveBeenCalledOnce()
    expect(replace).toHaveBeenCalledWith('https://wa.me/example?text=PDF')
    expect(add).toHaveBeenCalledWith(expect.objectContaining({ title: 'whatsapp_manual.attachPdf' }))
    w.unmount()
  })
})
