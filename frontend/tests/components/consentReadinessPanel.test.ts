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

  it('sends a corrected value even after the field leaves missingVariables', async () => {
    const wrapper = await mountSuspended(ConsentReadinessPanel, {
      props: {
        missingVariables: ['treatment_teeth'],
        allVariables: ['treatment_teeth'],
        canWritePatient: false,
        hideActions: true
      }
    })
    const input = wrapper.get('input')
    await input.setValue('36')
    await input.trigger('blur')
    // Server preview now marks treatment_teeth as no longer missing.
    await wrapper.setProps({ missingVariables: [] })
    await input.setValue('46')
    await input.trigger('blur')
    const events = wrapper.emitted('commit')
    expect(events).toHaveLength(2)
    expect(events![1]![0]).toEqual({
      overrides: { treatment_teeth: '46' },
      saveToPatient: false
    })
    wrapper.unmount()
  })

  it('never sets saveToPatient on blur and only saves to patient record on explicit Continue', async () => {
    const wrapper = await mountSuspended(ConsentReadinessPanel, {
      props: {
        missingVariables: ['patient_id_document'],
        allVariables: ['patient_id_document'],
        canWritePatient: true,
        hideActions: false
      }
    })
    const input = wrapper.get('[data-testid="missing-input-patient_id_document"]')
    await input.setValue('12345678Z')
    await input.trigger('blur')
    const commits = wrapper.emitted('commit')
    expect(commits).toHaveLength(1)
    expect(commits![0]![0]).toEqual({
      overrides: { patient_id_document: '12345678Z' },
      saveToPatient: false
    })

    // Explicit Continue honours the ticked checkbox by default.
    await wrapper.get('[data-testid="consent-complete-continue"]').trigger('click')
    const completes = wrapper.emitted('complete')
    expect(completes).toHaveLength(1)
    expect(completes![0]![0]).toEqual({
      overrides: { patient_id_document: '12345678Z' },
      saveToPatient: true
    })

    // Unticking the checkbox before Continue keeps saveToPatient false.
    const checkbox = wrapper.get('[data-testid="consent-save-to-patient"]')
    await checkbox.trigger('click')
    await wrapper.get('[data-testid="consent-complete-continue"]').trigger('click')
    expect(wrapper.emitted('complete')![1]![0]).toEqual({
      overrides: { patient_id_document: '12345678Z' },
      saveToPatient: false
    })
    wrapper.unmount()
  })
})
