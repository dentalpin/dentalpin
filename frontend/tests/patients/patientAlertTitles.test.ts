import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { computed, defineComponent, h, ref } from 'vue'
import PatientHeaderAlertsChips from '../../../backend/app/modules/patients_clinical/frontend/components/header/PatientHeaderAlertsChips.vue'
import { patientAlertTitle } from '../../../backend/app/modules/patients_clinical/frontend/utils/patientAlertTitle'
import type { PatientAlert } from '~~/app/types'

// #1676: the header alert chips printed the API's Spanish `title`
// ("Embarazada (12 semanas)") whatever the UI language.

const en = vi.hoisted(() => ({ messages: {} as Record<string, unknown> }))
en.messages = JSON.parse(
  readFileSync(resolve(__dirname, '../../i18n/locales/en.json'), 'utf-8')
) as Record<string, unknown>

function lookup(key: string): string | undefined {
  let node: unknown = en.messages
  for (const part of key.split('.')) {
    if (node === null || typeof node !== 'object') return undefined
    node = (node as Record<string, unknown>)[part]
  }
  return typeof node === 'string' ? node : undefined
}

mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params: Record<string, unknown> = {}) =>
    (lookup(key) ?? key).replace(/\{(\w+)\}/g, (_, name: string) => String(params[name])),
  locale: ref('en')
}))

// What GET /patients_clinical/patients/{id}/alerts answers (Spanish titles).
const ALERTS: PatientAlert[] = [
  { type: 'allergy', severity: 'critical', title: 'Alergia: Penicillin', details: 'Anaphylaxis', params: { name: 'Penicillin' } },
  { type: 'pregnancy', severity: 'high', title: 'Embarazada (12 semanas)', params: { week: 12 } },
  { type: 'anticoagulant', severity: 'critical', title: 'Anticoagulantes: Warfarin', details: 'INR: 2.5', params: { medication: 'Warfarin', inr: 2.5 } },
  { type: 'anticoagulant', severity: 'critical', title: 'Anticoagulantes', params: { medication: null, inr: null } },
  { type: 'anesthesia_reaction', severity: 'critical', title: 'Reacción adversa a anestesia', params: {} },
  { type: 'systemic_disease', severity: 'high', title: 'Diabetes mellitus', params: { name: 'Diabetes mellitus' } }
]

// With module layers linked the real usePatientAlerts runs over useApi; in
// CI (no layers) the vi.stubGlobal stand-in runs.
mockNuxtImport('useApi', () => () => ({ get: vi.fn().mockResolvedValue({ data: { alerts: ALERTS } }) }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))
mockNuxtImport('useDataBus', () => () => ({ on: vi.fn(), publish: vi.fn() }))

const TooltipStub = defineComponent({
  setup: (_, { slots }) => () => h('span', slots.default?.())
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('PatientHeaderAlertsChips (#1676)', () => {
  it('labels the alerts in the UI language, not the Spanish API title', async () => {
    vi.stubGlobal('usePatientAlerts', () => ({
      alerts: computed(() => ALERTS),
      getAlertIcon: () => 'i-lucide-alert-circle',
      getSeverityColor: () => 'error'
    }))
    const wrapper = await mountSuspended(PatientHeaderAlertsChips, {
      props: { ctx: { patient: { id: 'p-1' } } },
      // UTooltip needs the app's TooltipProvider; render its trigger only.
      global: { stubs: { UTooltip: TooltipStub } }
    })
    await flushPromises()
    const text = wrapper.text()

    expect(text).toContain('Allergy: Penicillin')
    expect(text).toContain('Pregnant (week 12)')
    expect(text).toContain('Anticoagulants: Warfarin')
    expect(text).toContain('Adverse reaction to anesthesia')
    // A systemic disease is the clinic's own text: shown as entered.
    expect(text).toContain('Diabetes mellitus')
    expect(text).not.toMatch(/Alergia|Embarazada|Anticoagulantes|Reacción/)
  })
})

describe('patientAlertTitle (#1676)', () => {
  const t = (key: string, params: Record<string, unknown> = {}) =>
    (lookup(key) ?? key).replace(/\{(\w+)\}/g, (_, name: string) => String(params[name]))

  it('labels the alerts the header leaves out and the ones without a value', () => {
    expect(patientAlertTitle({ type: 'lactating', severity: 'medium', title: 'En período de lactancia', params: {} }, t))
      .toBe('Breastfeeding')
    expect(patientAlertTitle({ type: 'pregnancy', severity: 'high', title: 'Embarazada', params: { week: null } }, t))
      .toBe('Pregnant')
  })

  it('falls back to the API title for a response without params', () => {
    expect(patientAlertTitle({ type: 'allergy', severity: 'high', title: 'Alergia: Latex' }, t))
      .toBe('Alergia: Latex')
  })
})
