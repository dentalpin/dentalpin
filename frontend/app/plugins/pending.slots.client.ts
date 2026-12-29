/**
 * Mounts the "Pending" counters card in the dashboard attention slot.
 * Client-only: slot entries carry components, which the SSR payload
 * cannot serialize.
 */
import { defineAsyncComponent } from 'vue'
import { registerSlot } from '~/composables/useModuleSlots'
import { hasAnyPendingSource } from '~/composables/usePendingCounters'

export default defineNuxtPlugin(() => {
  const { can } = usePermissions()
  const active = useActiveModulesState()

  registerSlot('dashboard.attention', {
    id: 'host.dashboard.pending',
    labelKey: 'dashboard.pending.title',
    component: defineAsyncComponent(() => import('~/components/home/PendingCard.vue')),
    order: 5,
    condition: () => hasAnyPendingSource(can, active.value)
  })
})
