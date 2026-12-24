import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import PerformedTreatmentFields from '#module-layers/odontogram/frontend/components/odontogram/PerformedTreatmentFields.vue'
import type { TreatmentCreate } from '~~/app/types'

const { post } = vi.hoisted(() => ({ post: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ post }))
mockNuxtImport('useI18n', () => () => ({ t: (k: string) => k, locale: ref('en') }))
mockNuxtImport('useCurrency', () => () => ({ symbol: () => '€', format: (value: string) => `${value} €` }))
mockNuxtImport('usePermissions', () => () => ({ can: () => false }))

vi.stubGlobal('useVisitProfessional', () => async () => null)
afterAll(() => vi.unstubAllGlobals())

const PATIENT_ID = '00000000-0000-4000-8000-000000000010'
const CATALOG_ITEM_ID = '55555555-5555-4555-8555-555555555551'

describe('PerformedTreatmentFields price-preview status', () => {
  beforeEach(() => {
    post.mockReset()
  })

  it('sends status "planned" instead of the UI status "existing" to price-preview', async () => {
    post.mockResolvedValue({
      data: {
        price: '120.00',
        catalog_names: { en: 'Synthetic crown' }
      }
    })

    const treatment: TreatmentCreate = {
      scope: 'tooth',
      tooth_numbers: [16],
      catalog_item_id: CATALOG_ITEM_ID,
      status: 'existing'
    }

    const wrapper = await mountSuspended(PerformedTreatmentFields, {
      props: {
        patientId: PATIENT_ID,
        treatment,
        modelValue: null
      },
      global: {
        stubs: {
          PerformedBySelect: { template: '<div />' },
          Money: { template: '<span />' }
        }
      }
    })

    await flushPromises()

    expect(post).toHaveBeenCalledWith(
      `/api/v1/odontogram/patients/${PATIENT_ID}/treatments/price-preview`,
      expect.objectContaining({ status: 'planned' }),
      { errorToast: false }
    )
    expect(post.mock.calls[0]?.[1]).not.toMatchObject({ status: 'existing' })

    wrapper.unmount()
  })
})
