import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { reactive, ref } from 'vue'
import PipelineTabPanel from '../../module_layers/treatment_plan/frontend/components/treatment-plans/PipelineTabPanel.vue'

// A "do not contact" patient stays in the pipeline without contact actions.

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string) => key,
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))

afterEach(() => vi.unstubAllGlobals())

it.each([[false, 1, 0], [true, 0, 1]])('do_not_contact=%s', async (flag, actions, badges) => {
  const row = {
    plan_id: 'plan-1',
    plan_number: 'PLAN-2026-0001',
    plan_title: null,
    plan_status: 'active',
    days_in_status: 3,
    closure_reason: null,
    items_total: 2,
    items_completed: 0,
    patient: { id: 'p-1', first_name: 'Ana', last_name: 'Kiss', phone: '+34600111222', do_not_contact: flag },
    budget: null,
    next_appointment: null
  }
  get.mockResolvedValue({ data: [row], total: 1, page: 1, page_size: 20 })
  // CI's frontend-test registers no module layers: provide the composable.
  vi.stubGlobal('usePipeline', () => ({
    rows: ref([row]),
    total: ref(1),
    page: ref(1),
    pageSize: ref(20),
    loading: ref(false),
    filters: reactive({}),
    fetchPipeline: vi.fn()
  }))
  const wrapper = await mountSuspended(PipelineTabPanel, { props: { tab: 'sin_cita', q: '' } })
  await flushPromises()

  expect(wrapper.text()).toContain('Ana Kiss')
  expect(wrapper.findAll('[aria-label="pipeline.actions.call"]')).toHaveLength(actions)
  expect(wrapper.findAll('[aria-label="pipeline.actions.whatsapp"]')).toHaveLength(actions)
  expect(wrapper.findAll('[data-testid="do-not-contact"]')).toHaveLength(badges)
})
