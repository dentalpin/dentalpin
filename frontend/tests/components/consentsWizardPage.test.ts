import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import NewConsentPage from '../../module_layers/documents/frontend/pages/consents/new.vue'

const get = vi.fn(async (path: string) => {
  if (path.endsWith('/consent-templates')) {
    return { data: [{ id: 't1', title: 'Endodoncia', body: 'x', is_active: true, purpose: 'treatment' }] }
  }
  return { data: [] }
})
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), delete: vi.fn(), raw: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true, canAny: () => true, isAdmin: ref(true) }))

describe('new consent wizard', () => {
  it('starts on step 1 and cannot move on without a patient and a template', async () => {
    const wrapper = await mountSuspended(NewConsentPage)
    await flushPromises()
    try {
      expect(wrapper.find('[data-testid="wizard-steps"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="wizard-step-1"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="wizard-step-2"]').exists()).toBe(false)
      const next = wrapper.get('[data-testid="wizard-next-1"]')
      expect(next.attributes('disabled')).toBeDefined()
    } finally { wrapper.unmount() }
  })
})
