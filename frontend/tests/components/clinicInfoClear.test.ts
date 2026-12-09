import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import ClinicInfoPage from '~/components/settings/pages/ClinicInfoPage.vue'

// #1342: emptying the phone, e-mail or an address line in Settings → Clinic
// info must send null (clear), not drop the key (which keeps the old value).

const updateClinic = vi.fn(async () => null)
const currentClinic = ref({
  id: 'c-1',
  name: 'Clínica Sol',
  tax_id: 'B12345678',
  legal_name: null,
  address: { street: 'Calle Vieja 1', city: 'Madrid', postal_code: '28001', country: 'ES' },
  phone: '+34911111111',
  email: 'old@clinic.es',
  timezone: 'Europe/Madrid',
  currency: 'EUR'
})

mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('useLocale', () => () => ({ currentLocale: ref('en') }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useClinic', () => () => ({
  isLoading: ref(false),
  currentClinic,
  updateClinic
}))

describe('Settings → Clinic info: clearing contact fields (#1342)', () => {
  it('sends null for an emptied phone, e-mail and address line', async () => {
    const wrapper = await mountSuspended(ClinicInfoPage)
    try {
      await wrapper.find('button').trigger('click') // "Edit"
      await flushPromises()

      const inputs = wrapper.findAll('input')
      const byValue = (v: string) => {
        const input = inputs.find(i => (i.element as HTMLInputElement).value === v)
        if (!input) throw new Error(`no input with value ${v}`)
        return input
      }
      await byValue('+34911111111').setValue('')
      await byValue('old@clinic.es').setValue('')
      await byValue('Calle Vieja 1').setValue('')
      await byValue('Madrid').setValue('')
      await byValue('28001').setValue('')
      // Required field emptied: must not be sent as a clear.
      await byValue('B12345678').setValue('')

      await wrapper.find('form').trigger('submit')
      await flushPromises()

      expect(updateClinic).toHaveBeenCalledTimes(1)
      const body = (updateClinic.mock.calls[0] as unknown[])[0] as Record<string, unknown>
      expect(body.phone).toBeNull()
      expect(body.email).toBeNull()
      expect(body.address).toMatchObject({ street: null, city: null, postal_code: null, country: 'ES' })
      expect(body.tax_id).toBeUndefined()
      expect(body.name).toBe('Clínica Sol')
    } finally { wrapper.unmount() }
  })
})
