import { mountSuspended } from '@nuxt/test-utils/runtime'
import { describe, expect, it } from 'vitest'
import ConditionsList from '#module-layers/odontogram/frontend/components/clinical/ConditionsList.vue'

/**
 * Diagnosis tab: a whole-mouth / whole-arch condition has no `teeth[]`, so
 * the per-tooth rows skipped it while the card header still counted it,
 * leaving an expanded card with an empty body.
 */
function condition(id: string, clinical_type: string, scope: string, arch: string | null, teeth: number[]) {
  return {
    id,
    clinical_type,
    scope,
    arch,
    status: 'existing',
    catalog_item: null,
    teeth: teeth.map((tooth_number, i) => ({
      id: `${id}-t${i}`,
      tooth_record_id: `r${tooth_number}`,
      tooth_number,
      role: null,
      surfaces: null
    }))
  }
}

describe('ConditionsList global conditions', () => {
  it('lists a whole-mouth condition that has no teeth', async () => {
    const wrapper = await mountSuspended(ConditionsList, {
      props: { conditions: [condition('c1', 'prophylaxis', 'global_mouth', null, [])] }
    })

    expect(wrapper.findAll('li')).toHaveLength(1)
    const text = wrapper.text()
    expect(text).toContain('General conditions')
    expect(text).toContain('prophylaxis')
  })

  it('shows the arch of a whole-arch condition next to the per-tooth rows', async () => {
    const wrapper = await mountSuspended(ConditionsList, {
      props: {
        conditions: [
          condition('c1', 'crown', 'tooth', null, [16]),
          condition('c2', 'prophylaxis', 'global_arch', 'upper', [])
        ]
      }
    })

    expect(wrapper.findAll('li')).toHaveLength(2)
    const text = wrapper.text()
    expect(text).toContain('16')
    expect(text).toContain('Upper arch')
  })
})
