import { defineAsyncComponent } from 'vue'
import { registerSlot } from '~~/app/composables/useModuleSlots'
import { PERMISSIONS } from '~~/app/config/permissions'

export default defineNuxtPlugin(() => {
  const active = useActiveModulesState()
  const installed = () => !!active.value?.some(module => module.name === 'whatsapp_manual')
  const button = defineAsyncComponent(() => import('../components/ManualWhatsAppButton.vue'))

  registerSlot('patient.summary.actions', {
    id: 'whatsapp_manual.patient.summary.actions',
    component: button,
    permission: PERMISSIONS.whatsappManual.write,
    condition: installed,
    order: 30
  })

  // Mobile agenda quick actions (#1692): agenda cannot read WhatsApp
  // consent, so the only WhatsApp entry there is this tray draft, which
  // the gateway and the tray re-check against the patient's consent.
  registerSlot('appointment.mobile.quick_actions', {
    id: 'whatsapp_manual.appointment.mobile.quick_actions',
    component: button,
    permission: PERMISSIONS.whatsappManual.write,
    condition: (ctx) => {
      const patient = (ctx as { patient?: { id?: string, phone?: string | null } | null }).patient
      return installed() && !!patient?.id && !!patient.phone
    },
    order: 30
  })

  registerSlot('app.overlays', {
    id: 'whatsapp_manual.navigation-count',
    component: defineAsyncComponent(() => import('../components/ManualWhatsAppNavigation')),
    permission: PERMISSIONS.whatsappManual.read,
    condition: installed
  })
})
