import type { Invoice, PaginatedResponse } from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'

export interface QuoteInvoice {
  id: string
  number: string | null
  status: Invoice['status']
  total: number
  balanceDue: number
}

export interface QuoteBilling {
  /** Net collected on the budget (before it is invoiced) */
  collected: number
  /** What is still pending on the budget itself */
  pending: number
  /**
   * All live (not cancelled / voided) invoices made from this budget. `null` means
   * "unknown" (the lookup failed or billing.read is missing): the card must offer
   * neither Invoice nor Collect then, or the same work could be billed or collected twice.
   */
  invoices: QuoteInvoice[] | null
  unknownReason: 'denied' | 'error' | null
}

/**
 * What has been collected and invoiced for each quote, read from the payments and
 * billing modules (nothing is written here). Collecting and invoicing themselves use
 * those modules' own modals and wizard, so every rule they have (on-account question,
 * allocation to the invoice) stays in one place.
 */
export function useQuoteBilling() {
  const api = useApi()
  const { can } = usePermissions()
  const { fetchBudgetSummaries, fetchPatientLedger } = usePayments()
  const byBudget = ref<Record<string, QuoteBilling>>({})
  /** Patient's general on-account balance. Information only: it is never applied from here. */
  const onAccount = ref(0)

  async function loadInvoices(budgetId: string): Promise<Pick<QuoteBilling, 'invoices' | 'unknownReason'>> {
    if (!can(PERMISSIONS.billing.read)) return { invoices: null, unknownReason: 'denied' }
    try {
      const list = await api.get<PaginatedResponse<Invoice>>(
        `/api/v1/billing/invoices?budget_id=${budgetId}&page_size=100`,
        { errorToast: false }
      )
      const invoices = list.data
        .filter(row => !row.credit_note_for_id && row.status !== 'cancelled' && row.status !== 'voided')
        .map(row => ({
          id: row.id,
          number: row.invoice_number,
          status: row.status,
          total: Number(row.total),
          balanceDue: Number(row.balance_due ?? 0)
        }))
      return { invoices, unknownReason: null }
    } catch {
      return { invoices: null, unknownReason: 'error' }
    }
  }

  async function refresh(budgetIds: string[], patientId?: string) {
    if (!budgetIds.length) return
    if (patientId && can(PERMISSIONS.payments.recordRead)) {
      const ledger = await fetchPatientLedger(patientId)
      onAccount.value = Number(ledger?.on_account_balance ?? 0)
    }
    const summaries = can(PERMISSIONS.payments.recordRead)
      ? await fetchBudgetSummaries(budgetIds)
      : {}
    const next: Record<string, QuoteBilling> = {}
    await Promise.all(budgetIds.map(async (id) => {
      const summary = summaries[id] as { collected?: string | number, pending?: string | number } | undefined
      next[id] = {
        collected: Number(summary?.collected ?? 0),
        pending: Number(summary?.pending ?? 0),
        ...await loadInvoices(id)
      }
    }))
    byBudget.value = { ...byBudget.value, ...next }
  }

  return { byBudget, onAccount, refresh }
}
