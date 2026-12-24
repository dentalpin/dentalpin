import type { OverdueInvoice } from '~~/app/types'

// The hero tile and the panel mount together: share one request.
let overdueInFlight: Promise<OverdueInvoice[]> | null = null

/**
 * Shared state for reports widgets on the home dashboard. Overdue
 * invoices are shared by the hero tile and the attention panel, which
 * refetch on every mount (the app has no <KeepAlive>) and keep showing
 * the cached rows meanwhile. ``overdue`` holds the capped rows (oldest first);
 * the count and balance come from the server's uncapped totals (#1501).
 */
export function useHomeReports() {
  const { fetchOverdueInvoices } = useReports()

  const overdue = useState<OverdueInvoice[]>('reports.home:overdue', () => [])
  const overdueTotal = useState<number>('reports.home:overdue-total', () => 0)
  const overdueBalance = useState<number>('reports.home:overdue-balance', () => 0)
  const overdueLoaded = useState<boolean>('reports.home:overdue-loaded', () => false)

  function loadOverdue(): Promise<OverdueInvoice[]> {
    overdueInFlight ??= fetchOverdue().finally(() => {
      overdueInFlight = null
    })
    return overdueInFlight
  }

  async function fetchOverdue(): Promise<OverdueInvoice[]> {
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
