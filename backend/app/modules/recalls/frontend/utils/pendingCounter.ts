/**
 * "Patients to contact" counter for the Home "Pending" card. The card and its states live
 * in the host; this module registers its own counter (permission, endpoint,
 * filters, link) from its plugin. Count and link share ONE filter definition
 * so the number always matches the list it opens.
 */
import type { PendingCounterSpec } from '~~/app/composables/usePendingRegistry'
import { PERMISSIONS } from '~~/app/config/permissions'

export const recallsPendingCounter: PendingCounterSpec = {
  id: 'calls',
  module: 'recalls',
  permission: PERMISSIONS.recalls.read,
  labelKey: 'recalls.callList',
  icon: 'i-lucide-phone-call',
  tone: 'default',
  order: 10,
  buildQuery: () => {
    const filters = { overdue: 'true', status: 'to_call' }
    return {
      to: `/recalls?${new URLSearchParams({ overdue: filters.overdue, month: '', status: filters.status }).toString()}`,
      apiUrls: [`/api/v1/recalls/?${new URLSearchParams({ ...filters, page_size: '1' }).toString()}`],
      responseShape: 'paginated'
    }
  }
}
