import { mountSuspended } from '@nuxt/test-utils/runtime'
import { describe, expect, it } from 'vitest'
import ConsentReadinessPanel from '../../module_layers/documents/frontend/components/consent/ConsentReadinessPanel.vue'

describe('ConsentReadinessPanel', () => {
  it('keeps every row and flips completed ones to ready as the server list shrinks', async () => {
    const wrapper = await mountSuspended(ConsentReadinessPanel, {
      props: {
        missingVariables: ['patient_id_document', 'treatment_teeth'],
        allVariables: ['patient_id_document', 'treatment_teeth'],
        canWritePatient: true,
        hideActions: true
      }
    })
    const rows = () => wrapper.findAll('[data-ready]')
    expect(rows()).toHaveLength(2)
    expect(rows().every(row => row.attributes('data-ready') === 'false')).toBe(true)
    await wrapper.setProps({ missingVariables: ['treatment_teeth'] })
    expect(rows()).toHaveLength(2)
    expect(rows().filter(row => row.attributes('data-ready') === 'true')).toHaveLength(1)
    await wrapper.setProps({ missingVariables: [] })
    expect(rows().every(row => row.attributes('data-ready') === 'true')).toBe(true)
    wrapper.unmount()
  })

  it('emits commit with the typed value when a field loses focus', async () => {
    const wrapper = await mountSuspended(ConsentReadinessPanel, {
      props: {
        missingVariables: ['treatment_teeth'],
        allVariables: ['treatment_teeth'],
        canWritePatient: false,
        hideActions: true
      }
    })
    const input = wrapper.get('input')
    await input.setValue('36, 37')
    await input.trigger('blur')
    const events = wrapper.emitted('commit')
    expect(events).toBeTruthy()
    expect(JSON.stringify(events![0])).toContain('36, 37')
    wrapper.unmount()
  })
})
