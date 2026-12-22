import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { computed, defineComponent, h, ref } from 'vue'
import MedicalHistoryForm from '../../../backend/app/modules/patients_clinical/frontend/components/patient/MedicalHistoryForm.vue'
import MedicalHistoryCard from '../../../backend/app/modules/patients_clinical/frontend/components/summary/MedicalHistoryCard.vue'

// #1754: the medical-history editor and the summary card printed the stored
// allergy codes ("critical", "drug", "(high)") instead of their labels.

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
  t: (key: string, params?: unknown) =>
    lookup(key) ?? (typeof params === 'string' ? params : key),
  // Like pt-BR, which has none of these keys: t() falls back, te() does not.
  te: (key: string, loc?: string) => loc === 'en' && lookup(key) !== undefined,
  locale: ref('en')
}))

const history = (allergies: unknown[]) => ({
  allergies,
  systemic_diseases: [],
  medications: [],
  surgical_history: []
})

const STORED = history([
  { name: 'Penicillin', type: 'drug', severity: 'high' },
  { name: 'Pollen', severity: 'severe' }
])

// With module layers linked the real useMedicalHistory / usePatientAlerts run
// over useApi; in CI (no layers) the vi.stubGlobal stand-ins run.
mockNuxtImport('useApi', () => () => ({
  get: vi.fn(async (path: string) =>
    path.includes('alerts') ? { data: { alerts: [] } } : { data: STORED })
}))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

// Render every accordion section open, whatever its defaultOpen does.
const AccordionStub = defineComponent({
  props: { items: { type: Array, default: () => [] } },
  setup: (props, { slots }) => () =>
    h('div', (props.items as { slot: string }[]).map(item => slots[item.slot]?.()))
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('MedicalHistoryForm allergy rows (#1754)', () => {
  it('labels severity and type in the UI language', async () => {
    const wrapper = await mountSuspended(MedicalHistoryForm, {
      props: {
        modelValue: history([
          { name: 'Penicillin', type: 'drug', severity: 'critical' },
          { name: 'Latex', type: 'material', severity: 'low' }
        ]) as never
      },
      global: { stubs: { UAccordion: AccordionStub } }
    })
    const text = wrapper.text()

    expect(text).toContain('Critical')
    expect(text).toContain('Drug')
    expect(text).toContain('Low')
    expect(text).toContain('Material')
    expect(text).not.toMatch(/\bcritical\b|\bdrug\b|\bmaterial\b/)
  })

  it('shows a value outside the vocabulary as stored', async () => {
    const wrapper = await mountSuspended(MedicalHistoryForm, {
      props: { modelValue: history([{ name: 'Pollen', type: 'seasonal', severity: 'severe' }]) as never },
      global: { stubs: { UAccordion: AccordionStub } }
    })
    const text = wrapper.text()

    expect(text).toContain('seasonal')
    expect(text).toContain('severe')
    expect(text).not.toContain('patients.medicalHistory')
  })
})

describe('MedicalHistoryCard allergy list (#1754)', () => {
  it('labels the severity in the UI language', async () => {
    vi.stubGlobal('useMedicalHistory', () => ({
      medicalHistory: computed(() => STORED),
      isLoading: ref(false)
    }))
    vi.stubGlobal('usePatientAlerts', () => ({ alerts: ref([]), isLoading: ref(false) }))
    const wrapper = await mountSuspended(MedicalHistoryCard, {
      props: { ctx: { patient: { id: 'p-1' } } } as never
    })
    await flushPromises()
    const text = wrapper.text().replace(/\s+/g, ' ')

    expect(text).toContain('Penicillin (High)')
    expect(text).toContain('Pollen (severe)')
  })
})
