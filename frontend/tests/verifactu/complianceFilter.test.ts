import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import FilterChipMulti from '../../app/components/shared/FilterChipMulti.vue'
import ComplianceFilter from '../../../backend/app/modules/verifactu/frontend/components/verifactu/ComplianceFilter.vue'

mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key }))

it('shares one severity chip and the problems shortcut through the billing callback', async () => {
  const ctx = reactive({
    severity: [] as string[],
    onChange: vi.fn((next: string[]) => { ctx.severity = next })
  })
  const wrapper = await mountSuspended(ComplianceFilter, { props: { ctx } })
  const chip = wrapper.getComponent(FilterChipMulti)
  expect(wrapper.findAll('button')).toHaveLength(2)
  expect(chip.props('items').map(item => item.value)).toEqual(['ok', 'warning', 'pending', 'error'])

  chip.vm.$emit('update:modelValue', ['pending'])
  expect(ctx.onChange).toHaveBeenLastCalledWith(['pending'])
  const shortcut = wrapper.findAll('button')[1]!
  await shortcut.trigger('click')
  expect(chip.props('modelValue')).toEqual(['error', 'warning'])
  await shortcut.trigger('click')
  expect(ctx.onChange).toHaveBeenLastCalledWith([])
  wrapper.unmount()
})
