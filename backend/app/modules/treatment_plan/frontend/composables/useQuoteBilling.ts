import type { ApiResponse, Invoice, PaginatedResponse } from '~~/app/types'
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
  /**
   * Budget lines with how much of each is already on a live invoice (drafts count,
   * credit notes subtract: the server derives it, #175). Compared by quantity, never by
   * amount, so discounts, a price changed when performing or a credit note do not matter.
   */
  lines: { treatmentId: string | null, quantity: number, invoiced: number }[] | null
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

  async function loadInvoices(budgetId: string, credited: Record<string, number> | null): Promise<Pick<QuoteBilling, 'invoices' | 'lines' | 'unknownReason'>> {
    if (!can(PERMISSIONS.billing.read) || !can(PERMISSIONS.budget.read)) {
      return { invoices: null, lines: null, unknownReason: 'denied' }
    }
    if (!credited) return { invoices: null, lines: null, unknownReason: 'error' }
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
          // A credit note (rectificativa) does not touch the original's own balance: net it here.
          balanceDue: Math.max(0, Number(row.balance_due ?? 0) - (credited[row.id] ?? 0))
        }))
      const budget = await api.get<ApiResponse<{
        items: { treatment_id: string | null, quantity: number, invoiced_quantity: number }[]
      }>>(`/api/v1/budget/budgets/${budgetId}`, { errorToast: false })
      const lines = budget.data.items.map(row => ({
        treatmentId: row.treatment_id,
        quantity: Number(row.quantity),
        invoiced: Number(row.invoiced_quantity ?? 0)
      }))
      return { invoices, lines, unknownReason: null }
    } catch {
      return { invoices: null, lines: null, unknownReason: 'error' }
    }
  }

  /** Issued credit notes of the patient, summed per rectified invoice (positive amounts). */
  async function loadCredited(patientId?: string): Promise<Record<string, number> | null> {
    if (!patientId || !can(PERMISSIONS.billing.read)) return {}
    try {
      const list = await api.get<PaginatedResponse<Invoice>>(
        `/api/v1/billing/invoices?patient_id=${patientId}&is_credit_note=true&page_size=100`,
        { errorToast: false }
      )
      const credited: Record<string, number> = {}
      for (const row of list.data) {
        if (!row.credit_note_for_id || row.status === 'draft' || row.status === 'cancelled' || row.status === 'voided') continue
        credited[row.credit_note_for_id] = (credited[row.credit_note_for_id] ?? 0) + Math.abs(Number(row.total))
      }
      return credited
    } catch {
      return null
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
    const credited = await loadCredited(patientId)
    const next: Record<string, QuoteBilling> = {}
    await Promise.all(budgetIds.map(async (id) => {
      const summary = summaries[id] as { collected?: string | number, pending?: string | number } | undefined
      next[id] = {
        collected: Number(summary?.collected ?? 0),
        pending: Number(summary?.pending ?? 0),
        ...await loadInvoices(id, credited)
      }
    }))
    byBudget.value = { ...byBudget.value, ...next }
  }

  return { byBudget, onAccount, refresh }
}
