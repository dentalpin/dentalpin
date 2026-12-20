import { mountSuspended } from '@nuxt/test-utils/runtime'
import { USelect, USelectMenu } from '#components'
import { useAppConfig } from '#imports'
import { describe, expect, it } from 'vitest'

describe('select menu width', () => {
  it.each([
    { name: 'select', component: USelect, width: 'max-w-(--reka-select-content-available-width)' },
    { name: 'selectMenu', component: USelectMenu, width: 'max-w-(--reka-combobox-content-available-width)' }
  ] as const)('caps $name content at its available width and renders truncatable labels', async ({ name, component, width }) => {
    expect(useAppConfig().ui?.[name]?.slots?.content?.split(' ')).toContain(width)

    const wrapper = await mountSuspended(component, {
      props: { open: true, portal: false, items: ['Short', 'A much longer option label'] }
    })
    try {
      expect(wrapper.get('[data-slot="content"]').classes()).toContain(width)
      const labels = wrapper.findAll('[data-slot="itemLabel"]')
      expect(labels.map(label => label.text())).toEqual(['Short', 'A much longer option label'])
      expect(labels.every(label => label.classes().includes('truncate'))).toBe(true)
    } finally {
      wrapper.unmount()
    }
  })
})
