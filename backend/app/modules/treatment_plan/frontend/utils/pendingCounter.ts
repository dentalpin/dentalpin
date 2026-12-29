/**
 * Plans without an appointment counter for the Home "Pending" card. The card and its states live
 * in the host; this module registers its own counter (permission, endpoint,
 * filters, link) from its plugin. Count and link share ONE filter definition
 * so the number always matches the list it opens.
 */
import type { PendingCounterSpec } from '~~/app/composables/usePendingRegistry'
import { PERMISSIONS } from '~~/app/config/permissions'

export const treatmentPlanPendingCounter: PendingCounterSpec = {
  id: 'plans',
  module: 'treatment_plan',
  permission: PERMISSIONS.treatmentPlans.read,
  labelKey: 'treatmentPlans.pendingCounter',
  icon: 'i-lucide-clipboard-list',
  tone: 'default',
  order: 30,
  buildQuery: () => {
    const filters = { tab: 'sin_cita' }
    return {
      to: `/treatment-plans?${new URLSearchParams(filters).toString()}`,
      apiUrls: [
        `/api/v1/treatment_plan/treatment-plans/pipeline?${new URLSearchParams({ ...filters, page_size: '1' }).toString()}`
      ],
      responseShape: 'paginated'
    }
  }
}
