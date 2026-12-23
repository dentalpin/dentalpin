import { PERMISSIONS } from '~~/app/config/permissions'
import type { ApiResponse } from '~~/app/types'

/**
 * Context-free state accessor (only ``useState`` / ``useClinicState``).
 * Safe to evaluate inside slot ``condition`` predicates without calling
 * setup-only composables like ``useApi`` / ``useI18n``.
 */
export function useUnifiedOdontogramState() {
  const { currentClinic } = useClinicState()
  const enabled = useState<boolean>('treatmentPlan:unifiedOdontogramEnabled', () => false)
  const loadedClinicId = useState<string | null>('treatmentPlan:unifiedOdontogramLoadedClinic', () => null)
  const saving = useState<boolean>('treatmentPlan:unifiedOdontogramSaving', () => false)

  const effectiveEnabled = computed(() => {
    const clinic = currentClinic.value
    if (!clinic?.id) return false
    if (loadedClinicId.value === clinic.id) return enabled.value
    return clinic.settings?.unified_odontogram_enabled === true
  })

  return { enabled, loadedClinicId, saving, effectiveEnabled }
}

/** Whether this clinic uses the single odontogram. Off by default; a failed read keeps it off. */
export function useUnifiedOdontogramSetting() {
  const api = useApi()
  const { can } = usePermissions()
  const { currentClinic } = useClinicState()
  const { enabled, loadedClinicId, saving, effectiveEnabled } = useUnifiedOdontogramState()

  const loaded = computed(() => {
    const clinicId = currentClinic.value?.id
    return !!clinicId && loadedClinicId.value === clinicId
  })

  async function load(force = false) {
    const clinicId = currentClinic.value?.id
    if (!clinicId || !can(PERMISSIONS.treatmentPlans.read)) {
      enabled.value = false
      loadedClinicId.value = null
      return false
    }
    if (!force && loadedClinicId.value === clinicId) return enabled.value
    try {
      const { data } = await api.get<ApiResponse<{ unified_odontogram_enabled: boolean }>>(
        '/api/v1/treatment_plan/settings',
        { query: { clinic_id: clinicId }, errorToast: false }
      )
      enabled.value = data.unified_odontogram_enabled === true
    } catch {
      enabled.value = false
    }
    loadedClinicId.value = clinicId
    return enabled.value
  }

  async function save(value: boolean) {
    const clinicId = currentClinic.value?.id
    if (!clinicId) return
    saving.value = true
    try {
      await api.put('/api/v1/treatment_plan/settings', { unified_odontogram_enabled: value }, {
        query: { clinic_id: clinicId }
      })
      enabled.value = value
      loadedClinicId.value = clinicId
      if (currentClinic.value?.id === clinicId) {
        currentClinic.value = {
          ...currentClinic.value,
          settings: {
            ...(currentClinic.value.settings ?? {}),
            unified_odontogram_enabled: value
          }
        }
      }
    } finally {
      saving.value = false
    }
  }

  return { enabled, effectiveEnabled, loaded, saving, load, save }
}
