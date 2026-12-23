import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, reactive } from 'vue'
import InvoiceVerifactuSlot from '../../../backend/app/modules/verifactu/frontend/components/verifactu/InvoiceVerifactuSlot.vue'

// #1810: the slot keeps living while the page's invoice changes. Invoice A's
// live record (rejected banner, record id for Regenerate and retry) must not
// carry over to invoice B.

const { get, retryRecord } = vi.hoisted(() => ({
  get: vi.fn(),
  retryRecord: vi.fn(async () => ({}))
}))

mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

const recordA = {
  id: 'rec-A',
  state: 'rejected',
  aeat_codigo_error: 4102,
  aeat_descripcion_error: 'NIF A no identificado'
}

beforeEach(() => {
  vi.stubGlobal('useVerifactu', () => ({
    getLatestRecordForInvoice: async (id: string) => {
      const r = await get(`/api/v1/verifactu/records?invoice_id=${id}&page_size=1`) as { data: unknown[] }
      return r.data?.[0] ?? null
    },
    retryRecord,
    checkNif: vi.fn()
  }))
  vi.stubGlobal('useInvoices', () => ({ updateBillingParty: vi.fn(), fetchInvoice: vi.fn() }))
  get.mockReset()
  retryRecord.mockClear()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

async function mountFor(ctx: { invoice: Record<string, unknown>, clinic: Record<string, unknown> }) {
  const Host = defineComponent({ setup: () => () => h(InvoiceVerifactuSlot, { ctx }) })
  const w = await mountSuspended(Host)
  await flushPromises()
  return w
}

describe('InvoiceVerifactuSlot when the invoice changes (#1810)', () => {
  let wrapper: VueWrapper | undefined

  afterEach(() => {
    wrapper?.unmount()
    wrapper = undefined
  })

  it('drops the previous invoice record when the new invoice has none', async () => {
    get.mockImplementation(async (url: string) =>
      ({ data: url.includes('invoice_id=inv-A') ? [recordA] : [] }))
    const ctx = reactive({
      invoice: { id: 'inv-A', compliance_data: { ES: { state: 'rejected' } } } as Record<string, unknown>,
      clinic: { country: 'ES' }
    })
    wrapper = await mountFor(ctx)
    expect(wrapper.text()).toContain('NIF A no identificado')

    ctx.invoice = { id: 'inv-B', status: 'draft', compliance_data: null }
    await flushPromises()

    expect(wrapper.text()).not.toContain('NIF A no identificado')
    expect(wrapper.findAll('button').some(b => b.text().includes('verifactu.queue.regenerateAndRetry'))).toBe(false)
    expect(retryRecord).not.toHaveBeenCalled()
  })

  it('ignores a record that arrives for the previous invoice after the switch', async () => {
    let resolveA: ((v: unknown) => void) | undefined
    get.mockImplementation((url: string) => url.includes('invoice_id=inv-A')
      ? new Promise((resolve) => { resolveA = resolve })
      : Promise.resolve({ data: [] }))
    const ctx = reactive({
      invoice: { id: 'inv-A', compliance_data: null } as Record<string, unknown>,
      clinic: { country: 'ES' }
    })
    wrapper = await mountFor(ctx)

    ctx.invoice = { id: 'inv-B', status: 'draft', compliance_data: null }
    await flushPromises()
    resolveA?.({ data: [recordA] })
    await flushPromises()

    expect(wrapper.text()).not.toContain('NIF A no identificado')
  })
})
