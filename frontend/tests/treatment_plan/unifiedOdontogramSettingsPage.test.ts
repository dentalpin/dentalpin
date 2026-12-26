import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import UnifiedOdontogramSettingsPage from '#module-layers/treatment_plan/frontend/components/settings/UnifiedOdontogramSettingsPage.vue'
import { PERMISSIONS } from '~/config/permissions'

const { get, put, toastAdd, granted, clinicRef } = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  toastAdd: vi.fn(),
  granted: { value: new Set<string>() },
  clinicRef: {
    value: { id: 'clinic-1', settings: {} as Record<string, unknown> }
  }
}))

mockNuxtImport('useApi', () => () => ({ get, put }))
mockNuxtImport('useToast', () => () => ({ add: toastAdd }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('usePermissions', () => () => ({
  can: (p: string) => granted.value.has(p),
  canAny: (...ps: string[]) => ps.some(p => granted.value.has(p)),
  isAdmin: ref(true)
}))
mockNuxtImport('useClinicState', () => () => ({
  currentClinic: ref(clinicRef.value)
}))

describe('UnifiedOdontogramSettingsPage', () => {
  beforeEach(() => {
    get.mockReset()
    put.mockReset()
    toastAdd.mockReset()
    granted.value = new Set([PERMISSIONS.treatmentPlans.read, PERMISSIONS.admin.clinicWrite])
    clinicRef.value = { id: 'clinic-1', settings: {} }
    useState<boolean>('treatmentPlan:unifiedOdontogramEnabled').value = false
    useState<string | null>('treatmentPlan:unifiedOdontogramLoadedClinic').value = null
    useState<boolean>('treatmentPlan:unifiedOdontogramSaving').value = false
  })

  it('loads the current flag and saves changes via PUT /settings', async () => {
    get.mockResolvedValue({ data: { unified_odontogram_enabled: false } })
    put.mockResolvedValue({ data: { unified_odontogram_enabled: true } })

    const wrapper = await mountSuspended(UnifiedOdontogramSettingsPage)
    await flushPromises()

    expect(get).toHaveBeenCalledExactlyOnceWith(
      '/api/v1/treatment_plan/settings',
      { query: { clinic_id: 'clinic-1' }, errorToast: false }
    )
    expect(wrapper.text()).toContain('treatmentPlans.unifiedOdontogram.settings.intro')
    expect(wrapper.text()).toContain('treatmentPlans.unifiedOdontogram.settings.changePlan')

    const toggle = wrapper.find('[data-testid="unified-odontogram-settings-switch"]')
    expect(toggle.exists()).toBe(true)
    await toggle.trigger('click')
    await flushPromises()

    expect(put).toHaveBeenCalledExactlyOnceWith(
      '/api/v1/treatment_plan/settings',
      { unified_odontogram_enabled: true },
      { query: { clinic_id: 'clinic-1' } }
    )
    expect(useState<boolean>('treatmentPlan:unifiedOdontogramEnabled').value).toBe(true)
    expect(toastAdd).toHaveBeenCalledWith(expect.objectContaining({
      title: 'treatmentPlans.unifiedOdontogram.settings.saved',
      color: 'success'
    }))
  })
})
