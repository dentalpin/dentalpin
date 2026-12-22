import type { Invoice, PaginatedResponse } from '~~/app/types'
import { PERMISSIONS } from '~~/app/config/permissions'

export interface QuoteBilling {
  /** Net collected on the budget (before it is invoiced) */
  collected: number
  /** What is still pending on the budget itself */
  pending: number
  /** The live (not cancelled / voided) invoice made from this budget, if any */
  invoice: {
    id: string
    number: string | null
    status: Invoice['status']
    total: number
    balanceDue: number
  } | null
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

  async function loadInvoice(budgetId: string): Promise<QuoteBilling['invoice']> {
    if (!can(PERMISSIONS.billing.read)) return null
    try {
      const list = await api.get<PaginatedResponse<Invoice>>(
        `/api/v1/billing/invoices?budget_id=${budgetId}&page_size=100`,
        { errorToast: false }
      )
      const live = list.data.find(row =>
        !row.credit_note_for_id && row.status !== 'cancelled' && row.status !== 'voided'
      )
      return live
        ? {
            id: live.id,
            number: live.invoice_number,
            status: live.status,
            total: Number(live.total),
            balanceDue: Number(live.balance_due ?? 0)
          }
        : null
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
    const next: Record<string, QuoteBilling> = {}
    await Promise.all(budgetIds.map(async (id) => {
      const summary = summaries[id] as { collected?: string | number, pending?: string | number } | undefined
      next[id] = {
        collected: Number(summary?.collected ?? 0),
        pending: Number(summary?.pending ?? 0),
        invoice: await loadInvoice(id)
      }
    }))
    byBudget.value = { ...byBudget.value, ...next }
  }

  return { byBudget, onAccount, refresh }
}
