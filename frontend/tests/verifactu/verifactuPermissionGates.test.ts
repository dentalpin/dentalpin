import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RejectedGlobalBanner from '../../../backend/app/modules/verifactu/frontend/components/verifactu/RejectedGlobalBanner.vue'
import InvoiceVerifactuSlot from '../../../backend/app/modules/verifactu/frontend/components/verifactu/InvoiceVerifactuSlot.vue'
import QueuePage from '../../../backend/app/modules/verifactu/frontend/pages/settings/verifactu/queue.vue'

// The banner polls GET /verifactu/health (needs verifactu.settings.read)
// and the invoice slot fetches GET /verifactu/records (needs
// verifactu.records.read). Calling either without the permission makes
// useApi toast "Access denied" (#1269).

const { get, granted, listQueue } = vi.hoisted(() => ({
  get: vi.fn(async (_url: string) => ({ data: [] as unknown })),
  granted: { value: [] as string[] },
  listQueue: vi.fn(async (_state: string) => [] as unknown[])
}))

mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.includes(p)
}))

beforeEach(() => {
  // Layer composables are not auto-imports in CI (no module layers);
  // with layers linked the real ones run against the mocked useApi.
  vi.stubGlobal('useVerifactu', () => ({
    health: async () => (await get('/api/v1/verifactu/health') as { data: unknown }).data,
    getLatestRecordForInvoice: async (id: string) => {
      const r = await get(`/api/v1/verifactu/records?invoice_id=${id}&page_size=1`) as { data: unknown[] }
      return r.data?.[0] ?? null
    },
    retryRecord: vi.fn(),
    listQueue,
    retryAllRejected: vi.fn(),
    listRecordAttempts: vi.fn(async () => []),
    processNow: vi.fn(),
    checkNif: async (value: string) =>
      (await get(`/api/v1/verifactu/nif-check?value=${encodeURIComponent(value)}`) as { data: unknown }).data
  }))
  vi.stubGlobal('useInvoices', () => ({ updateBillingParty: vi.fn(), fetchInvoice: vi.fn() }))
  get.mockReset()
  get.mockImplementation(async () => ({ data: [] }))
  listQueue.mockReset()
  listQueue.mockImplementation(async () => [])
})

afterEach(() => {
  vi.unstubAllGlobals()
})

const calledHealth = () => get.mock.calls.some(([url]) => String(url).includes('/verifactu/health'))
const calledNifCheck = () => get.mock.calls.some(([url]) => String(url).includes('/verifactu/nif-check'))
const calledRecords = () => get.mock.calls.some(([url]) => String(url).includes('/verifactu/records'))

describe('RejectedGlobalBanner permission gate (#1269)', () => {
  it('does not poll /health with only records.read (dentist, receptionist)', async () => {
    granted.value = ['verifactu.records.read']
    const w = await mountSuspended(RejectedGlobalBanner)
    await flushPromises()
    expect(calledHealth()).toBe(false)
    w.unmount()
  })

  it('does not poll /health with only queue.manage', async () => {
    granted.value = ['verifactu.queue.manage']
    const w = await mountSuspended(RejectedGlobalBanner)
    await flushPromises()
    expect(calledHealth()).toBe(false)
    w.unmount()
  })

  it('polls /health with settings.read', async () => {
    granted.value = ['verifactu.settings.read']
    get.mockResolvedValueOnce({ data: { rejected_count: 0 } })
    const w = await mountSuspended(RejectedGlobalBanner)
    await flushPromises()
    expect(calledHealth()).toBe(true)
    w.unmount()
  })
})

describe('InvoiceVerifactuSlot permission gate (#1269)', () => {
  const ctx = { invoice: { id: 'inv-1', compliance_data: { ES: { state: 'accepted' } } }, clinic: { country: 'ES' } }

  it('skips the live-record fetch without records.read (hygienist, assistant)', async () => {
    granted.value = ['billing.read']
    await mountSuspended(InvoiceVerifactuSlot, { props: { ctx } })
    await flushPromises()
    expect(calledRecords()).toBe(false)
  })

  it('fetches the live record with records.read', async () => {
    granted.value = ['billing.read', 'verifactu.records.read']
    await mountSuspended(InvoiceVerifactuSlot, { props: { ctx } })
    await flushPromises()
    expect(calledRecords()).toBe(true)
  })
})

describe('InvoiceVerifactuSlot rejected-alert actions (#1269)', () => {
  const ctx = {
    invoice: { id: 'inv-1', billing_tax_id: 'B12345678', compliance_data: { ES: { state: 'rejected' } } },
    clinic: { country: 'ES' }
  }
  const stubs = { UModal: { template: '<div><slot name="body" /><slot name="footer" /></div>' } }

  async function mountRejected() {
    const w = await mountSuspended(InvoiceVerifactuSlot, { props: { ctx }, global: { stubs } })
    await flushPromises()
    return w
  }
  const hasRegenerate = (w: Awaited<ReturnType<typeof mountRejected>>) =>
    w.findAll('button').some(b => b.text().includes('verifactu.queue.regenerateAndRetry'))

  async function blurTaxId(w: Awaited<ReturnType<typeof mountRejected>>) {
    await w.findAll('button').find(b => b.text().includes('verifactu.queue.ctas.edit_billing_party'))!.trigger('click')
    await flushPromises()
    const inputs = w.findAll('input')
    await inputs[inputs.length - 1]!.trigger('blur')
    await flushPromises()
  }

  it('hides Regenerate without queue.manage (dentist, receptionist)', async () => {
    granted.value = ['billing.read', 'billing.write', 'verifactu.records.read']
    const w = await mountRejected()
    expect(hasRegenerate(w)).toBe(false)
  })

  it('shows Regenerate with queue.manage', async () => {
    granted.value = ['billing.read', 'billing.write', 'verifactu.records.read', 'verifactu.queue.manage']
    const w = await mountRejected()
    expect(hasRegenerate(w)).toBe(true)
  })

  it('skips the NIF check without settings.read', async () => {
    granted.value = ['billing.read', 'billing.write', 'verifactu.records.read']
    const w = await mountRejected()
    await blurTaxId(w)
    expect(calledNifCheck()).toBe(false)
  })

  it('runs the NIF check with settings.read', async () => {
    granted.value = ['billing.read', 'billing.write', 'verifactu.records.read', 'verifactu.settings.read']
    get.mockImplementation(async (url: string) =>
      ({ data: String(url).includes('nif-check') ? { warning: null } : [] }))
    const w = await mountRejected()
    await blurTaxId(w)
    expect(calledNifCheck()).toBe(true)
  })
})

// "Edit customer data" saves through PATCH /billing-party (billing.write);
// "Fix my fiscal data" opens /settings/general/clinic (admin.clinic.read to
// open, admin.clinic.write to save). Roles without them got the button and
// then a locked page or an "Access denied" toast.
describe('InvoiceVerifactuSlot rejected-alert edit actions', () => {
  const ctx = {
    invoice: { id: 'inv-1', billing_tax_id: 'B12345678', compliance_data: { ES: { state: 'rejected' } } },
    clinic: { country: 'ES' }
  }
  async function labels() {
    const w = await mountSuspended(InvoiceVerifactuSlot, { props: { ctx } })
    await flushPromises()
    return { w, labels: w.findAll('button').map(b => b.text()) }
  }

  it('hides both edits for billing.read only (hygienist)', async () => {
    granted.value = ['billing.read']
    const { w, labels: l } = await labels()
    expect(l.some(x => x.includes('verifactu.queue.ctas.edit_billing_party'))).toBe(false)
    expect(l.some(x => x.includes('verifactu.queue.ctas.edit_clinic'))).toBe(false)
    expect(w.text()).toContain('verifactu.invoiceBanner.clinicDataAdminOnly')
  })

  it('shows only the billing-party edit with billing.write (dentist, assistant, receptionist)', async () => {
    granted.value = ['billing.read', 'billing.write', 'verifactu.records.read']
    const { w, labels: l } = await labels()
    expect(l.some(x => x.includes('verifactu.queue.ctas.edit_billing_party'))).toBe(true)
    expect(l.some(x => x.includes('verifactu.queue.ctas.edit_clinic'))).toBe(false)
    expect(w.text()).toContain('verifactu.invoiceBanner.clinicDataAdminOnly')
  })

  it('hides the clinic edit with admin.clinic.read alone', async () => {
    granted.value = ['billing.read', 'billing.write', 'admin.clinic.read']
    const { labels: l } = await labels()
    expect(l.some(x => x.includes('verifactu.queue.ctas.edit_clinic'))).toBe(false)
  })

  it('shows both edits for admin', async () => {
    granted.value = ['billing.read', 'billing.write', 'admin.clinic.read', 'admin.clinic.write']
    const { w, labels: l } = await labels()
    expect(l.some(x => x.includes('verifactu.queue.ctas.edit_billing_party'))).toBe(true)
    expect(l.some(x => x.includes('verifactu.queue.ctas.edit_clinic'))).toBe(true)
    expect(w.text()).not.toContain('verifactu.invoiceBanner.clinicDataAdminOnly')
  })
})

describe('AEAT queue edit_clinic link', () => {
  const item = {
    id: 'rec-1',
    invoice_id: 'inv-1',
    serie_numero: 'F-1',
    importe_total: '10.00',
    state: 'pending',
    aeat_codigo_error: 4116,
    aeat_descripcion_error: 'NIF emisor',
    aeat_descripcion_error_es: null,
    aeat_error_cta: 'edit_clinic',
    submission_attempt: 1
  }
  async function clinicLinks() {
    listQueue.mockImplementation(async () => [item])
    const w = await mountSuspended(QueuePage)
    await flushPromises()
    return w.findAll('a').filter(a => a.attributes('href') === '/settings/general/clinic').length
  }

  it('hides the link with queue.manage but no clinic settings access', async () => {
    granted.value = ['verifactu.queue.manage']
    expect(await clinicLinks()).toBe(0)
  })

  it('shows the link with admin.clinic.read and write', async () => {
    granted.value = ['verifactu.queue.manage', 'admin.clinic.read', 'admin.clinic.write']
    expect(await clinicLinks()).toBe(1)
  })
})
