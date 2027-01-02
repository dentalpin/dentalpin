import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { flushPromises } from '@vue/test-utils'
import PatientDetailPage from '#module-layers/patients/frontend/pages/patients/[id].vue'

const { get, query } = vi.hoisted(() => ({ get: vi.fn(), query: { returnTo: undefined as unknown } }))

mockNuxtImport('useApi', () => () => ({ get, del: vi.fn() }))
mockNuxtImport('useToast', () => () => ({ add: vi.fn() }))
mockNuxtImport('useRoute', () => () => ({ params: { id: 'p-1' }, query, fullPath: '/patients/p-1' }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('usePermissions', () => () => ({ can: () => false }))
vi.stubGlobal('useMedicalHistory', () => ({
  medicalHistory: ref(null),
  isLoaded: ref(false),
  error: ref(null),
  isSaving: ref(false),
  fetchMedicalHistory: vi.fn(),
  saveMedicalHistory: vi.fn()
}))

async function banner(returnTo: unknown) {
  query.returnTo = returnTo
  const wrapper = await mountSuspended(PatientDetailPage, { shallow: true })
  await flushPromises()
  const found = wrapper.find('.alert-surface-info[role="status"]')
  const html = found.exists() ? found.html() : null
  wrapper.unmount()
  return html
}

describe('return link of the patient page', () => {
  beforeEach(() => {
    get.mockReset()
    get.mockImplementation((url: string) => Promise.resolve({
      data: url.endsWith('/extended') ? { id: 'p-1', first_name: 'Ana', last_name: 'Ruiz' } : null
    }))
    clearNuxtData()
  })

  it('goes back to the invoice page it came from', async () => {
    expect(await banner('/invoices/new?patient_id=p-1')).toContain('/invoices/new?patient_id=p-1')
  })

  it.each([
    'javascript:alert(1)',
    'https://x.test/',
    '//x.test/',
    '/\\x.test/',
    '/\t/x.test/',
    'invoices/1',
    ['/invoices/1', '/invoices/2']
  ])('is hidden for anything but a path of the app: %j', async (value) => {
    expect(await banner(value)).toBeNull()
  })
})
