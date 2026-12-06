import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import InvoiceSeriesPage from '#module-layers/billing/frontend/pages/settings/invoice-series/index.vue'

// #1492: emptying a series' description in the edit modal must send
// `description: null`. `PUT /series/{id}` reads a missing key as
// "unchanged", so dropping the key kept the old description.

mockNuxtImport('usePermissions', () => () => ({ can: () => true, isAdmin: ref(true) }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))

const series = [
  { id: 's-1', prefix: 'FAC', series_type: 'invoice', description: 'Serie 2025 (antigua)', current_number: 3, reset_yearly: true, is_default: true, is_active: true }
]
// With the billing layer loaded the real useInvoices runs on the mocked
// useApi; CI's frontend-test has no layers, so the global stub stands in.
const apiPut = vi.fn(async () => ({ data: series[0] }))
const stubUpdate = vi.fn(async () => series[0])
mockNuxtImport('useApi', () => () => ({ get: vi.fn(async () => ({ data: series })), post: vi.fn(), put: apiPut }))
vi.stubGlobal('useInvoices', () => ({
  fetchSeries: vi.fn(async () => series),
  createSeries: vi.fn(),
  updateSeries: stubUpdate,
  resetSeriesCounter: vi.fn()
}))

function sentBody(): Record<string, unknown> | undefined {
  const apiCall = apiPut.mock.calls[0] as unknown[] | undefined
  if (apiCall) return apiCall[1] as Record<string, unknown>
  const stubCall = stubUpdate.mock.calls[0] as unknown[] | undefined
  return stubCall?.[1] as Record<string, unknown> | undefined
}

describe('invoice series edit: clearing the description (#1492)', () => {
  it('sends description: null when the field is emptied', async () => {
    const wrapper = await mountSuspended(InvoiceSeriesPage, { attachTo: document.body })
    await flushPromises()
    try {
      await wrapper.find('button[aria-label="common.edit"]').trigger('click')
      await flushPromises()
      const input = document.querySelector<HTMLInputElement>('input[placeholder="invoiceSeries.descriptionPlaceholder"]')
      expect(input?.value).toBe('Serie 2025 (antigua)')
      input!.value = ''
      input!.dispatchEvent(new Event('input'))
      await flushPromises()
      input!.closest('form')!.dispatchEvent(new Event('submit', { cancelable: true }))
      await flushPromises()
      const body = sentBody()
      expect(body).toBeDefined()
      expect(body).toHaveProperty('description', null)
    } finally { wrapper.unmount() }
  })
})
