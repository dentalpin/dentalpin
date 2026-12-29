/**
 * Open tasks counter for the Home "Pending" card. The card and its states live
 * in the host; this module registers its own counter (permission, endpoint,
 * filters, link) from its plugin. Count and link share ONE filter definition
 * so the number always matches the list it opens.
 */
import type { PendingCounterSpec } from '~~/app/composables/usePendingRegistry'
import { PERMISSIONS } from '~~/app/config/permissions'

export const staffTasksPendingCounter: PendingCounterSpec = {
  id: 'openTasks',
  module: 'staff_tasks',
  permission: PERMISSIONS.staffTasks.read,
  labelKey: 'staffTasks.pendingCounter',
  icon: 'i-lucide-check-square',
  tone: 'default',
  order: 60,
  buildQuery: () => {
    const status = 'open'
    return {
      to: `/tasks?${new URLSearchParams({ status }).toString()}`,
      apiUrls: [`/api/v1/staff_tasks/?${new URLSearchParams({ task_status: status, page_size: '1' }).toString()}`],
      responseShape: 'paginated'
    }
  }
}
