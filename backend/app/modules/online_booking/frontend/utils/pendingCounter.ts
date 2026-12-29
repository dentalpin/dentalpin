/**
 * Online requests counter for the Home "Pending" card. The card and its states live
 * in the host; this module registers its own counter (permission, endpoint,
 * filters, link) from its plugin. Count and link share ONE filter definition
 * so the number always matches the list it opens.
 */
import type { PendingCounterSpec } from '~~/app/composables/usePendingRegistry'
import { PERMISSIONS } from '~~/app/config/permissions'

export const onlineBookingPendingCounter: PendingCounterSpec = {
  id: 'onlineRequests',
  module: 'online_booking',
  permission: PERMISSIONS.onlineBooking.read,
  labelKey: 'onlineBooking.pendingCounter',
  icon: 'i-lucide-calendar-clock',
  tone: 'warning',
  order: 40,
  buildQuery: () => ({
    to: '/online-booking',
    apiUrls: ['/api/v1/online_booking/requests/count'],
    responseShape: 'count'
  })
}
