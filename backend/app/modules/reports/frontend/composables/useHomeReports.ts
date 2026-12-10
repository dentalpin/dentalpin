import type { OverdueInvoice } from '~~/app/types'

/**
 * Shared state for reports widgets on the home dashboard. Overdue
 * invoices are fetched once and reused by the hero tile and the
 * attention panel. ``overdue`` holds the capped rows (oldest first);
 * the count and balance come from the server's uncapped totals (#1501).
 */
export function useHomeReports() {
  const { fetchOverdueInvoices } = useReports()

  const overdue = useState<OverdueInvoice[]>('reports.home:overdue', () => [])
  const overdueTotal = useState<number>('reports.home:overdue-total', () => 0)
  const overdueBalance = useState<number>('reports.home:overdue-balance', () => 0)
  const overdueLoaded = useState<boolean>('reports.home:overdue-loaded', () => false)

  async function loadOverdue(): Promise<OverdueInvoice[]> {
    const result = await fetchOverdueInvoices()
    overdue.value = result.data
    overdueTotal.value = result.total
    overdueBalance.value = Number(result.total_balance_due ?? 0)
    overdueLoaded.value = true
    return overdue.value
  }

  return {
    overdue: readonly(overdue),
    overdueTotal: readonly(overdueTotal),
    overdueBalance: readonly(overdueBalance),
    overdueLoaded: readonly(overdueLoaded),
    loadOverdue
  }
}
