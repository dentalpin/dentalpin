/**
 * Registers treatment_plan's settings page on the host registry.
 * Mounted as a card under ``/settings/clinical`` and as a full page at
 * ``/settings/clinical/unified-odontogram``.
 */
import { registerSettingsPage } from '~~/app/composables/useSettingsRegistry'
import { PERMISSIONS } from '~~/app/config/permissions'

export default defineNuxtPlugin(() => {
  registerSettingsPage({
    path: 'unified-odontogram',
    category: 'clinical',
    labelKey: 'treatmentPlans.unifiedOdontogram.settings.title',
    descriptionKey: 'treatmentPlans.unifiedOdontogram.settings.description',
    icon: 'i-lucide-layers',
    permission: PERMISSIONS.admin.clinicWrite,
    component: () => import('../components/settings/UnifiedOdontogramSettingsPage.vue'),
    searchKeywords: [
      'odontogram',
      'odontograma',
      'unified',
      'single',
      'unico',
      'único',
      'treatment plan',
      'plan de tratamiento'
    ],
    order: 20
  })
})
