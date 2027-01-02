import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import NewConsentPage from '../../module_layers/documents/frontend/pages/consents/new.vue'

const routeQuery = vi.hoisted(() => ({ value: {} as Record<string, string> }))
const previewMissing = vi.hoisted(() => ({ value: ['patient_id_document'] as string[] }))

const get = vi.fn(async (path: string) => {
  if (path.endsWith('/consent-templates')) {
    return { data: [{ id: 't1', title: 'Endodoncia', body: 'x', is_active: true, purpose: 'whatsapp' }] }
  }
  if (path.startsWith('/api/v1/patients/')) {
    return { data: { id: 'p1', first_name: 'Ana', last_name: 'Ejemplo' } }
  }
  if (path.includes('/consents/d1/preview')) {
    return {
      data: {
        id: 'd1',
        title: 'Endodoncia',
        body_html: '<p>Texto</p>',
        blank_count: previewMissing.value.length,
        missing_variables: [...previewMissing.value],
        strip: {
          patient_name: 'Ana Ejemplo',
          patient_id_document: null,
          patient_birth_date: null,
          professional_name: null,
          professional_license: null
        },
        is_minor: false
      }
    }
  }
  return { data: [] }
})

const post = vi.fn(async (path: string) => {
  if (path === '/api/v1/documents/consents') {
    return { data: { id: 'd1', missing_variables: ['patient_id_document'] } }
  }
  if (path === '/api/v1/documents/consents/d1/complete') {
    previewMissing.value = []
    return { data: { id: 'd1', missing_variables: [] } }
  }
  return { data: {} }
})

mockNuxtImport('useRoute', () => () => ({ query: routeQuery.value }))
mockNuxtImport('useApi', () => () => ({ get, post, put: vi.fn(), del: vi.fn(), delete: vi.fn(), raw: vi.fn() }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true, canAny: () => true, isAdmin: ref(true) }))

beforeEach(() => {
  routeQuery.value = {}
  previewMissing.value = ['patient_id_document']
  get.mockClear()
  post.mockClear()
})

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

  it('commits preview changes with save_to_patient=false on blur and only saves to patient record on Continue', async () => {
    routeQuery.value = { patient: 'p1', template: 't1' }
    const wrapper = await mountSuspended(NewConsentPage)
    await flushPromises()
    try {
      await wrapper.get('[data-testid="wizard-next-1"]').trigger('click')
      await flushPromises()
      expect(wrapper.find('[data-testid="wizard-step-2"]').exists()).toBe(true)

      const input = wrapper.get('[data-testid="missing-input-patient_id_document"]')
      await input.setValue('12345678Z')
      await input.trigger('blur')
      await flushPromises()

      const completeCalls = () => post.mock.calls.filter(([p]) => String(p).endsWith('/complete'))
      expect(completeCalls()).toHaveLength(1)
      expect(completeCalls()[0]![1]).toEqual({
        overrides: { patient_id_document: '12345678Z' },
        save_to_patient: false
      })

      // Correct the value after it left missing_variables and click explicit Continue.
      await input.setValue('99999999A')
      await wrapper.get('[data-testid="wizard-next-2"]').trigger('click')
      await flushPromises()

      expect(completeCalls()).toHaveLength(2)
      expect(completeCalls()[1]![1]).toEqual({
        overrides: { patient_id_document: '99999999A' },
        save_to_patient: true
      })
      expect(wrapper.find('[data-testid="wizard-step-3"]').exists()).toBe(true)
    } finally { wrapper.unmount() }
  })
})
