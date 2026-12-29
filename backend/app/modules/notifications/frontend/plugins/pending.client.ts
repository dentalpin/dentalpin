/**
 * Registers this module's counter on the host "Pending" card registry.
 * Client-only, like the other registration plugins.
 */
import { registerPendingCounter } from '~~/app/composables/usePendingRegistry'
import { notificationsPendingCounter } from '../utils/pendingCounter'

export default defineNuxtPlugin(() => {
  registerPendingCounter(notificationsPendingCounter)
})
