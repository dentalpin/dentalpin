import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import PatientVisualSelector from '../../app/components/shared/PatientVisualSelector.vue'

/**
 * The new-patient form's duplicate warning (#1373): it must recognise the
 * existing patient's phone whatever its spacing, dots or country prefix.
 * It used to strip only spaces, dashes and brackets, so "+34 612 34 56 78"
 * typed against a stored "612.34.56.78" stayed silent.
 */

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

const existing = { id: 'p-1', first_name: 'Ana', last_name: 'Lopez', phone: '612.34.56.78' }

interface SelectorState {
  mode: 'search' | 'create'
  form: { phone: string }
}

async function typePhone(wrapper: VueWrapper, phone: string) {
  const vm = wrapper.vm as unknown as SelectorState
  // Switch to the create form directly: enterCreateMode() also calls
  // firstNameRef.value?.focus(), and the UInput component ref has no
  // focus() method, so it throws an unhandled rejection here.
  vm.mode = 'create'
  await flushPromises()
  vm.form.phone = phone
  await flushPromises()
  // The lookup is debounced by 400 ms.
  await new Promise(resolve => setTimeout(resolve, 450))
  await flushPromises()
}

describe('PatientVisualSelector duplicate-phone warning (#1373)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    get.mockImplementation((url: string) =>
      Promise.resolve({ data: url.includes('/recent') ? [] : [existing] })
    )
  })
  afterEach(() => wrapper?.unmount())

  it('warns when the typed number differs only by country prefix and separators', async () => {
    wrapper = await mountSuspended(PatientVisualSelector)
    await typePhone(wrapper, '+34 612 34 56 78')

    expect(get).toHaveBeenCalledWith(
      expect.stringContaining('/api/v1/patients?search=%2B34+612+34+56+78'),
      expect.anything()
    )
    expect(wrapper.find('[data-testid="patient-selector-duplicate-warning"]').exists()).toBe(true)
  })

  it('stays silent for a different number', async () => {
    wrapper = await mountSuspended(PatientVisualSelector)
    await typePhone(wrapper, '612 34 56 79')

    expect(wrapper.find('[data-testid="patient-selector-duplicate-warning"]').exists()).toBe(false)
  })
})
