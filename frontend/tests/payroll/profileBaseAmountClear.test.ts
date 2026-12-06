import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import ProfilesPage from '../../../backend/app/modules/payroll/frontend/pages/payroll/profiles/index.vue'

/**
 * #1485: emptying the base amount when editing a profile left the key out
 * of the PATCH body, so the API kept the old amount. A cleared field must
 * send `base_amount: null` (the column is nullable).
 */
const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, post, patch, put: vi.fn(), del: vi.fn() }))

mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useCurrency', () => () => ({ currency: ref('EUR') }))

// CI runs without module layers, so the layer composable is not
// auto-imported there; this stub hits the same mocked useApi calls as the
// real one (which is used instead when the layers are registered).
vi.stubGlobal('usePayroll', () => ({
  listProfiles: () => get('/api/v1/payroll/profiles'),
  listStaff: () => get('/api/v1/auth/users'),
  createProfile: (payload: unknown) => post('/api/v1/payroll/profiles', payload),
  updateProfile: (id: string, payload: unknown) => patch(`/api/v1/payroll/profiles/${id}`, payload)
}))
afterAll(() => vi.unstubAllGlobals())

const PROFILE = {
  id: 'p-1',
  clinic_id: 'c-1',
  user_id: 'u-1',
  payment_type: 'monthly' as const,
  base_amount: '2500.00',
  currency: 'EUR',
  has_bank_account: true,
  bank_last_4: '1234',
  has_tax_id: false,
  tax_last_4: null,
  is_active: true,
  country_code: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z'
}

type PageVm = {
  openEdit: (p: typeof PROFILE) => void
  openCreate: () => void
  save: () => Promise<void>
  form: { base_amount: string | number, bank_account: string, user_id: string }
}

describe('payroll profile form base amount (#1485)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset().mockResolvedValue({ data: [], total: 0 })
    post.mockReset().mockResolvedValue({ data: PROFILE })
    patch.mockReset().mockResolvedValue({ data: PROFILE })
  })
  afterEach(() => wrapper?.unmount())

  async function mountPage(): Promise<PageVm> {
    wrapper = await mountSuspended(ProfilesPage, { shallow: true })
    await flushPromises()
    return wrapper.vm as unknown as PageVm
  }

  it('sends null when the base amount is emptied on edit', async () => {
    const vm = await mountPage()
    vm.openEdit(PROFILE)
    vm.form.base_amount = ''
    await vm.save()

    expect(patch).toHaveBeenCalledTimes(1)
    expect(patch.mock.calls[0]![0]).toBe('/api/v1/payroll/profiles/p-1')
    const payload = patch.mock.calls[0]![1] as Record<string, unknown>
    expect(payload).toHaveProperty('base_amount', null)
    // Secrets keep replace-to-edit: an empty input is still omitted.
    expect(payload).not.toHaveProperty('bank_account')
  })

  it('sends the typed base amount on edit', async () => {
    const vm = await mountPage()
    vm.openEdit(PROFILE)
    vm.form.base_amount = 2600
    await vm.save()

    expect(patch.mock.calls[0]![1]).toHaveProperty('base_amount', 2600)
  })

  it('omits an empty base amount on create', async () => {
    const vm = await mountPage()
    vm.openCreate()
    vm.form.user_id = 'u-2'
    await vm.save()

    expect(post.mock.calls[0]![1]).not.toHaveProperty('base_amount')
  })
})
