import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import PlansListPanel from '../../module_layers/treatment_plan/frontend/components/treatment-plans/PlansListPanel.vue'
import { useTreatmentPlans } from '../../module_layers/treatment_plan/frontend/composables/useTreatmentPlans'

// #1559: the plans list reloaded with `watch([currentPage, selectedStatuses])`
// and kept the current page on a status change. From page 3, a status with 4
// plans asked for page 3 of that status: "no plans", and no pager (it hides
// at one page). A filter change starts at page 1, with one request; a search
// change used to reset the page and load on top of the page watcher (two).

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({ t: (key: string) => key, locale: ref('en') }))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

// CI registers no module layers, so the layer composable is not auto-imported
// there: hand the panel the real one (it is the auto-import otherwise).
vi.stubGlobal('useTreatmentPlans', useTreatmentPlans)
afterAll(() => vi.unstubAllGlobals())

const stubs = { TreatmentPlanStatusBadge: true }

beforeEach(() => {
  get.mockReset()
  get.mockImplementation(async (url: string) => {
    const q = new URL(String(url), 'http://x').searchParams
    const filtered = q.getAll('status').length > 0 || q.get('search')
    const total = filtered ? 4 : 100
    const page = Number(q.get('page') ?? 1)
    const n = Math.max(0, Math.min(20, total - (page - 1) * 20))
    const data = Array.from({ length: n }, (_, i) => ({
      id: `p${(page - 1) * 20 + i}`, plan_number: `PLAN-${i}`, status: 'active', item_count: 0,
      patient_id: 'pat', created_at: '2026-12-01T10:00:00Z', updated_at: '2026-12-01T10:00:00Z'
    }))
    return { data, total, page, page_size: 20 }
  })
})

const requests = () => get.mock.calls.map(([url]) => {
  const q = new URL(String(url), 'http://x').searchParams
  return `${q.getAll('status').join(',') || q.get('search') || 'all'}:${q.get('page')}`
})

async function mountOnPage3(): Promise<VueWrapper> {
  const wrapper = await mountSuspended(PlansListPanel, { props: { q: '' }, global: { stubs } })
  await flushPromises()
  wrapper.findComponent({ name: 'PaginationBar' }).vm.$emit('update:page', 3)
  await flushPromises()
  return wrapper
}

describe('plans list filter (#1559)', () => {
  it('a status change from page 3 asks for page 1, once', async () => {
    const wrapper = await mountOnPage3()
    wrapper.findComponent({ name: 'USelectMenu' }).vm.$emit('update:modelValue', ['active'])
    await flushPromises()

    expect(requests()).toEqual(['all:1', 'all:3', 'active:1'])
    wrapper.unmount()
  })

  it('a search change from page 3 asks for page 1, once', async () => {
    const wrapper = await mountOnPage3()
    await wrapper.setProps({ q: 'ana' })
    await flushPromises()

    expect(requests()).toEqual(['all:1', 'all:3', 'ana:1'])
    wrapper.unmount()
  })

  it('a status change on page 1 loads once', async () => {
    const wrapper = await mountSuspended(PlansListPanel, { props: { q: '' }, global: { stubs } })
    await flushPromises()
    wrapper.findComponent({ name: 'USelectMenu' }).vm.$emit('update:modelValue', ['active'])
    await flushPromises()

    expect(requests()).toEqual(['all:1', 'active:1'])
    wrapper.unmount()
  })
})
