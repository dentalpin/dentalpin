/**
 * Quotes awaiting an answer counter for the Home "Pending" card. The card and its states live
 * in the host; this module registers its own counter (permission, endpoint,
 * filters, link) from its plugin. Count and link share ONE filter definition
 * so the number always matches the list it opens.
 */
import type { PendingCounterSpec } from '~~/app/composables/usePendingRegistry'
import { PERMISSIONS } from '~~/app/config/permissions'

export const budgetPendingCounter: PendingCounterSpec = {
  id: 'budgets',
  module: 'budget',
  permission: PERMISSIONS.budget.read,
  labelKey: 'budget.pendingCounter',
  icon: 'i-lucide-file-clock',
  tone: 'warning',
  order: 20,
  buildQuery: () => {
    const filters = { status: 'sent' }
    return {
      to: `/budgets?${new URLSearchParams(filters).toString()}`,
      apiUrls: [`/api/v1/budget/budgets?${new URLSearchParams({ ...filters, page_size: '1' }).toString()}`],
      responseShape: 'paginated'
    }
  }
}
