import { PERMISSIONS } from '~~/app/config/permissions'
import type { ApiResponse } from '~~/app/types'

/** Whether this clinic uses the single odontogram. Off by default; a failed read keeps it off. */
export function useUnifiedOdontogramSetting() {
  const api = useApi()
  const { can } = usePermissions()
  const { currentClinic } = useClinicState()
  const enabled = useState<boolean>('treatmentPlan:unifiedOdontogramEnabled', () => false)
  const loaded = useState<boolean>('treatmentPlan:unifiedOdontogramLoaded', () => false)

  async function load() {
    if (loaded.value) return enabled.value
    const clinicId = currentClinic.value?.id
    if (!clinicId || !can(PERMISSIONS.treatmentPlans.read)) return false
    try {
      const { data } = await api.get<ApiResponse<{ unified_odontogram_enabled: boolean }>>(
        '/api/v1/treatment_plan/settings',
        { query: { clinic_id: clinicId }, errorToast: false }
      )
      enabled.value = data.unified_odontogram_enabled === true
    } catch {
      enabled.value = false
    }
    loaded.value = true
    return enabled.value
  }

  async function save(value: boolean) {
    const clinicId = currentClinic.value?.id
    if (!clinicId) return
    await api.put('/api/v1/treatment_plan/settings', { unified_odontogram_enabled: value }, {
      query: { clinic_id: clinicId }
    })
    enabled.value = value
    loaded.value = true
  }

  return { enabled, load, save }
}
