import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import OverdueInvoicesPanel from '#module-layers/reports/frontend/components/home/OverdueInvoicesPanel.vue'
import OverdueHeroTile from '#module-layers/reports/frontend/components/home/OverdueHeroTile.vue'
import { useHomeReports } from '../../../backend/app/modules/reports/frontend/composables/useHomeReports'

/**
 * #1561: the overdue widgets only fetched while the shared "loaded" flag
 * was false; the onActivated refresh never ran (no <KeepAlive>). After a
 * payment elsewhere, Home kept listing the paid invoice until a reload.
 */
const { get, server } = vi.hoisted(() => ({
  get: vi.fn(),
  server: { overdue: [] as Array<{ balance_due: number }> }
}))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('useCurrency', () => () => ({ format: (n: number) => `EUR ${Number(n).toFixed(2)}` }))
// CI's frontend-test runs without module layers: provide the layer
// composables. With layers registered the real ones are auto-imported
// and reach the mocked useApi themselves.
vi.stubGlobal('useHomeReports', useHomeReports)
vi.stubGlobal('useReports', () => ({
  fetchOverdueInvoices: () => get('/api/v1/reports/billing/overdue')
}))

function invoice(id: string, patient: string) {
  return { id, invoice_number: `F-${id}`, patient_name: patient, balance_due: 100, due_date: '2026-11-01', days_overdue: 41 }
}

beforeEach(() => {
  get.mockReset()
  get.mockImplementation(() => Promise.resolve({
    data: server.overdue,
    total: server.overdue.length,
    total_balance_due: server.overdue.reduce((s, i) => s + i.balance_due, 0)
  }))
})

describe('home overdue widgets after leaving Home and coming back (#1561)', () => {
  it('drop an invoice paid in full meanwhile', async () => {
    server.overdue = [invoice('1', 'Eve Paid')]
    const panel = await mountSuspended(OverdueInvoicesPanel)
    const hero = await mountSuspended(OverdueHeroTile)
    await flushPromises()
    expect(panel.text()).toContain('Eve Paid')
    expect(hero.text()).toContain('EUR 100.00')
    const firstVisit = get.mock.calls.length
    panel.unmount()
    hero.unmount()

    server.overdue = [] // payment recorded on the invoice page
    const panel2 = await mountSuspended(OverdueInvoicesPanel)
    const hero2 = await mountSuspended(OverdueHeroTile)
    await flushPromises()
    expect(get.mock.calls.length).toBeGreaterThan(firstVisit)
    expect(panel2.text()).not.toContain('Eve Paid')
    expect(hero2.text()).not.toContain('EUR 100.00')
  })
})
