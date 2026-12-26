import { expect, it, vi } from 'vitest'
import { mockNuxtImport } from '@nuxt/test-utils/runtime'
import type { InvoiceListItem } from '~/types'

mockNuxtImport('useApi', () => () => ({
  get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn()
}))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: { value: 'en' } }))

const invoice: InvoiceListItem = {
  id: 'invoice-test',
  invoice_number: 'SYN-01',
  is_historical: true,
  status: 'issued',
  total: 100,
  total_paid: 0,
  balance_due: 0,
  created_at: '2026-11-18T00:00:00Z'
}

it.each(['draft', 'issued', 'partial', 'paid'] as const)(
  'keeps a historical %s invoice read-only',
  async (status) => {
    const { useInvoices } = await import('#module-layers/billing/frontend/composables/useInvoices')
    const actions = useInvoices()
    const historical = { ...invoice, status }

    expect(actions.canSend(historical)).toBe(false)
    expect(actions.canRecordPayment(historical)).toBe(false)
    expect(actions.canCreateCreditNote(historical)).toBe(false)
    expect(actions.canEdit(historical)).toBe(false)
    expect(actions.canIssue(historical)).toBe(false)
    expect(actions.canVoid(historical)).toBe(false)
  }
)

it('keeps collection, sending and credit notes available for operational issued invoices', async () => {
  const { useInvoices } = await import('#module-layers/billing/frontend/composables/useInvoices')
  const actions = useInvoices()
  const current = { ...invoice, is_historical: false, balance_due: 100 }

  expect(actions.canSend(current)).toBe(true)
  expect(actions.canRecordPayment(current)).toBe(true)
  expect(actions.canCreateCreditNote(current)).toBe(true)
})

it('hides collection and on-account actions on fully credited invoices while keeping them for partial credits', async () => {
  const { useInvoices } = await import('#module-layers/billing/frontend/composables/useInvoices')
  const actions = useInvoices()

  const baseDetail = {
    id: 'inv-credited',
    clinic_id: 'c1',
    patient_id: 'p1',
    invoice_number: 'FAC-2026-0001',
    sequential_number: 1,
    series_id: 's1',
    budget_id: undefined,
    credit_note_for_id: undefined,
    status: 'issued' as const,
    is_historical: false,
    payment_term_days: 30,
    billing_name: 'Paciente Sintetico',
    subtotal: 50,
    total_discount: 0,
    total_tax: 0,
    total: 50,
    total_paid: 0,
    balance_due: 0,
    credited_total: 50,
    is_fully_credited: true,
    created_by: 'u1',
    created_at: '2026-11-18T00:00:00Z',
    updated_at: '2026-11-18T00:00:00Z'
  }

  expect(actions.canRecordPayment(baseDetail)).toBe(false)
  expect(actions.canApplyOnAccount(baseDetail)).toBe(false)

  const partial = {
    ...baseDetail,
    credited_total: 20,
    balance_due: 30,
    is_fully_credited: false
  }
  expect(actions.canRecordPayment(partial)).toBe(true)
  expect(actions.canApplyOnAccount(partial)).toBe(true)

  const partialSettled = {
    ...partial,
    status: 'partial' as const,
    total_paid: 30,
    balance_due: 0
  }
  expect(actions.canRecordPayment(partialSettled)).toBe(false)
  expect(actions.canApplyOnAccount(partialSettled)).toBe(false)
})
