/**
 * Registers the WhatsApp (Evolution) page under Settings → Integrations.
 * Same boundary as the other modules: `~~` reaches the host shell only.
 */
import { registerSettingsPage } from '~~/app/composables/useSettingsRegistry'
import { PERMISSIONS } from '~~/app/config/permissions'

export default defineNuxtPlugin(() => {
  registerSettingsPage({
    path: 'whatsapp-evolution',
    category: 'integrations',
    labelKey: 'whatsapp_evolution.settings.title',
    descriptionKey: 'whatsapp_evolution.settings.description',
    icon: 'i-lucide-message-circle',
    permission: PERMISSIONS.whatsappEvolution.settingsWrite,
    component: () => import('../components/EvolutionSettingsPage.vue'),
    searchKeywords: ['whatsapp', 'evolution', 'qr', 'mensajes', 'messages', 'connect'],
    order: 52
  })
})
