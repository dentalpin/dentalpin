import { defineAsyncComponent } from 'vue'
import { registerSlot } from '~~/app/composables/useModuleSlots'
import { PERMISSIONS } from '~~/app/config/permissions'

/**
 * Slot registrations for the `notifications` module.
 *
 * The patient WhatsApp conversation thread (channel-agnostic comms log +
 * reply box) renders as a card on the patient summary. The per-patient
 * channel opt-out card (email/WhatsApp/SMS toggles) renders below it.
 * The slot registry is the only contract — no host import.
 *
 * `patient.timeline.entryDetail` lets a timeline entry whose source is a
 * communication message open its details (#1611). The timeline only knows the
 * entry's `source_table`/`source_id`; it imports nothing from here.
 */
export default defineNuxtPlugin(() => {
  registerSlot('patient.summary.cards', {
    id: 'notifications.patient.conversation',
    component: defineAsyncComponent(() => import('../components/ConversationThread.vue')),
    permission: PERMISSIONS.notifications.logsRead,
    order: 60
  })
  registerSlot('patient.summary.cards', {
    id: 'notifications.patient.prefs',
    component: defineAsyncComponent(() => import('../components/PatientNotificationPrefs.vue')),
    permission: PERMISSIONS.notifications.preferencesRead,
    order: 61
  })
  registerSlot('patient.timeline.entryDetail', {
    id: 'notifications.timeline.messageDetail',
    component: defineAsyncComponent(() => import('../components/timeline/CommunicationMessageDetail.vue')),
    permission: PERMISSIONS.notifications.logsRead,
    condition: ctx => (ctx as { sourceTable?: string }).sourceTable === 'communication_messages'
  })
  registerSlot('patient.detail.tabs', {
    id: 'notifications.patient.messages',
    labelKey: 'notifications.messages.tabTitle',
    component: defineAsyncComponent(() => import('../components/messages/PatientMessagesTab.vue')),
    permission: PERMISSIONS.notifications.logsRead,
    order: 20
  })
  registerSlot('app.overlays', {
    id: 'notifications.navigation-failed-count',
    component: defineAsyncComponent(() => import('../components/messages/MessagesNavigationBadge')),
    permission: PERMISSIONS.notifications.logsRead
  })
})
