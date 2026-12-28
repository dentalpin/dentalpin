import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { computed, ref } from 'vue'
import VatTypesPage from '#module-layers/catalog/frontend/pages/settings/vat-types/index.vue'

// #1940: `PUT /vat-types/{id}` stores `names` as sent. The edit modal sent
// only `{ [locale]: name }`, so editing in one language deleted the name
// in every other language.

const locale = ref('en')
mockNuxtImport('usePermissions', () => () => ({ can: () => true, isAdmin: ref(true) }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale }))

const vatType = {
  id: 'vt-1',
  clinic_id: 'c-1',
  names: { es: 'Superreducido' } as Record<string, string>,
  rate: 4,
  is_default: false,
  is_active: true,
  is_system: false
}
// With the catalog layer loaded the real useVatTypes runs on the mocked
// useApi; CI's frontend-test has no layers, so the global stub stands in.
const apiPut = vi.fn(async (_url: string, body: { names?: Record<string, string> }) => ({ data: { ...vatType, ...body } }))
const stubUpdate = vi.fn(async (_id: string, body: { names?: Record<string, string> }) => ({ ...vatType, ...body }))
mockNuxtImport('useApi', () => () => ({ get: vi.fn(async () => ({ data: [vatType] })), post: vi.fn(), put: apiPut, del: vi.fn() }))
vi.stubGlobal('useVatTypes', () => {
  const vatTypes = ref([vatType])
  const name = (vt: typeof vatType) => vt.names[locale.value] || vt.names.es || vt.names.en || ''
  return {
    vatTypes,
    isLoading: ref(false),
    activeVatTypes: computed(() => vatTypes.value),
    fetchVatTypes: vi.fn(async () => {}),
    createVatType: vi.fn(),
    updateVatType: stubUpdate,
    deleteVatType: vi.fn(),
    getVatTypeName: name,
    getVatTypeLabel: (vt: typeof vatType) => `${name(vt)} (${vt.rate}%)`
  }
})

function sentNames(): Record<string, string> | undefined {
  const apiCall = apiPut.mock.calls[0]
  if (apiCall) return apiCall[1].names
  return stubUpdate.mock.calls[0]?.[1].names
}

async function saveEdit(typed?: string): Promise<Record<string, string> | undefined> {
  const wrapper = await mountSuspended(VatTypesPage, { attachTo: document.body })
  await flushPromises()
  try {
    await wrapper.find('button[aria-label="common.edit"]').trigger('click')
    await flushPromises()
    const input = document.querySelector<HTMLInputElement>('input[placeholder="vatTypes.namePlaceholder"]')
    expect(input?.value).toBe('Superreducido')
    if (typed !== undefined) {
      input!.value = typed
      input!.dispatchEvent(new Event('input'))
      await flushPromises()
    }
    input!.closest('form')!.dispatchEvent(new Event('submit', { cancelable: true }))
    await flushPromises()
    return sentNames()
  } finally { wrapper.unmount() }
}

describe('VAT type edit keeps the other languages\' names (#1940)', () => {
  beforeEach(() => {
    apiPut.mockClear()
    stubUpdate.mockClear()
    locale.value = 'en'
  })

  it('adds the current language and keeps the existing one', async () => {
    expect(await saveEdit('Super-reduced')).toEqual({ es: 'Superreducido', en: 'Super-reduced' })
  })

  it('an untouched save does not copy the fallback name under the current language', async () => {
    expect(await saveEdit()).toEqual({ es: 'Superreducido' })
  })
})
