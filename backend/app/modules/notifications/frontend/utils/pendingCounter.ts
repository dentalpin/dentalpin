/**
 * Failed messages counter for the Home "Pending" card. The card and its states live
 * in the host; this module registers its own counter (permission, endpoint,
 * filters, link) from its plugin. Count and link share ONE filter definition
 * so the number always matches the list it opens.
 */
import type { PendingCounterSpec } from '~~/app/composables/usePendingRegistry'
import { PERMISSIONS } from '~~/app/config/permissions'
import { clinicNow, toISODate } from '~~/app/utils/wallClock'

export const FAILED_MESSAGES_LOOKBACK_DAYS = 7

/** Same start date for the count and the /messages link, in clinic time. */
export function failedMessagesDateFrom(timeZone?: string | null, now?: Date): string {
  const base = now ? new Date(now.getTime()) : clinicNow(timeZone)
  base.setDate(base.getDate() - FAILED_MESSAGES_LOOKBACK_DAYS)
  return toISODate(base)
}

export const notificationsPendingCounter: PendingCounterSpec = {
  id: 'failedMessages',
  module: 'notifications',
  permission: PERMISSIONS.notifications.logsRead,
  labelKey: 'notifications.pendingCounter',
  icon: 'i-lucide-mail-warning',
  tone: 'danger',
  order: 50,
  buildQuery: (ctx) => {
    const filters = {
      status: 'failed',
      date_from: failedMessagesDateFrom(ctx?.timeZone, ctx?.now)
    }
    return {
      to: `/messages?${new URLSearchParams(filters).toString()}`,
      apiUrls: [
        `/api/v1/notifications/logs?${new URLSearchParams({
          ...filters,
          direction: 'outbound',
          page_size: '1'
        }).toString()}`
      ],
      responseShape: 'paginated'
    }
  }
}
