import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import OrthoCard from '../../module_layers/orthodontics/frontend/components/summary/OrthoCard.vue'

// The patient summary renders `patient.summary.cards` entries with
// `:ctx="{ patient }"`. The card read a `patientId` prop that was never
// passed, so it listed every active case in the clinic and showed the
// first one on every patient's summary.

const listCases = vi.hoisted(() => vi.fn())
vi.mock('../../module_layers/orthodontics/frontend/composables/useOrthodontics', () => ({
  useOrthodontics: () => ({ listCases })
}))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  te: () => false,
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))

const PATIENT_A = '00000000-0000-4000-8000-00000000000a'
const PATIENT_B = '00000000-0000-4000-8000-00000000000b'

function orthoCase(patientId: string) {
  return {
    id: `case-${patientId}`,
    patient_id: patientId,
    appliance_type: 'metal_brackets',
    status: 'active',
    start_date: '2026-12-01',
    estimated_months: 18
  }
}

describe('orthodontics summary card', () => {
  beforeEach(() => listCases.mockReset())
  afterAll(() => vi.restoreAllMocks())

  it('asks only for the summary patient\'s cases', async () => {
    listCases.mockResolvedValue([])
    await mountSuspended(OrthoCard, { props: { ctx: { patient: { id: PATIENT_B } } } })
    await flushPromises()
    expect(listCases).toHaveBeenCalledTimes(1)
    expect(listCases).toHaveBeenCalledWith({ patient_id: PATIENT_B })
  })

  it('does not show another patient\'s active case', async () => {
    listCases.mockResolvedValue([orthoCase(PATIENT_A)])
    const wrapper = await mountSuspended(OrthoCard, { props: { ctx: { patient: { id: PATIENT_B } } } })
    await flushPromises()
    expect(wrapper.text()).not.toContain('orthodontics.card.title')
  })

  it('shows the patient\'s own active case', async () => {
    listCases.mockResolvedValue([orthoCase(PATIENT_B)])
    const wrapper = await mountSuspended(OrthoCard, { props: { ctx: { patient: { id: PATIENT_B } } } })
    await flushPromises()
    expect(wrapper.text()).toContain('orthodontics.card.title')
  })
})
