import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises, type VueWrapper } from '@vue/test-utils'
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { formatConversion } from '../../module_layers/recalls/frontend/composables/useRecalls'
import RecallsPage from '../../module_layers/recalls/frontend/pages/recalls/index.vue'

/**
 * #1456: the monthly call list asked for page 1 of 50 and never showed
 * ``total``, so a month with more than 50 recalls silently hid the rest.
 * The page must page through ``total``, show it, restart from page 1 when
 * a filter changes, and re-read the current page after a row action.
 */
const { get } = vi.hoisted(() => ({ get: vi.fn() }))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params?: Record<string, unknown>) =>
    params ? `${key}:${JSON.stringify(params)}` : key,
  locale: { value: 'en' }
}))
mockNuxtImport('usePermissions', () => () => ({ can: () => true }))

// CI runs without module layers, so the layer composable is not
// auto-imported there; this stub hits the same mocked useApi URLs as the
// real one (which is used instead when the layers are registered).
vi.stubGlobal('useRecalls', () => ({
  list: (filters: Record<string, unknown>) => {
    const qs = new URLSearchParams()
    for (const [k, v] of Object.entries(filters)) {
      if (v !== undefined && v !== null && v !== '') qs.append(k, String(v))
    }
    return get(`/api/v1/recalls/?${qs.toString()}`)
  },
  dashboardStats: () => get('/api/v1/recalls/stats/dashboard'),
  exportCsvUrl: () => '/api/v1/recalls/export.csv'
}))
afterAll(async () => {
  vi.unstubAllGlobals()
  // Allow the router progress animation to finish before the DOM is torn down.
  await new Promise(resolve => setTimeout(resolve, 600))
})

const TOTAL = 120

function respond(url: string) {
  if (url.includes('/stats/dashboard')) {
    return Promise.resolve({
      data: {
        due_this_week: 0,
        due_this_month: TOTAL,
        overdue: 0,
        scheduled_this_month: 0,
        completed_this_month: 0,
        conversion_rate: null
      }
    })
  }
  const params = new URL(url, 'http://x').searchParams
  const page = Number(params.get('page'))
  const size = Number(params.get('page_size'))
  const start = (page - 1) * size
  const data = Array.from({ length: Math.max(0, Math.min(size, TOTAL - start)) }, (_, i) => ({
    id: `r-${start + i}`,
    patient_id: `p-${start + i}`,
    status: 'pending',
    patient: { id: `p-${start + i}`, first_name: `P${String(start + i).padStart(3, '0')}`, last_name: 'Recall' }
  }))
  return Promise.resolve({ data, total: TOTAL, page, page_size: size })
}

function listCalls() {
  return get.mock.calls.map(c => c[0] as string).filter(u => !u.includes('/stats/'))
}

function lastListQuery() {
  return new URL(listCalls().at(-1)!, 'http://x').searchParams
}

// RecallList and MonthPickerDropdown are layer components: unresolved in
// CI, so register a named stub both as a global component and a stub.
const ListStub = defineComponent({
  name: 'RecallList',
  props: { items: { type: Array, default: () => [] }, isLoading: Boolean },
  emits: ['changed'],
  setup: () => () => h('div')
})
const MonthStub = defineComponent({ name: 'MonthPickerDropdown', props: { modelValue: String, disabled: Boolean }, setup: () => () => h('div') })
// Shallow stubs drop slots; the filter selects live in UFormField's slot.
const FieldStub = defineComponent({ name: 'UFormField', setup: (_, { slots }) => () => h('div', slots.default?.()) })

async function mountPage() {
  const w = await mountSuspended(RecallsPage, {
    shallow: true,
    global: {
      components: { RecallList: ListStub, MonthPickerDropdown: MonthStub },
      stubs: { RecallList: ListStub, MonthPickerDropdown: MonthStub, UFormField: FieldStub }
    }
  })
  await flushPromises()
  return w
}

const pager = (w: VueWrapper) => w.findComponent({ name: 'UPagination' })

describe('Recalls call list paging (#1456)', () => {
  let wrapper: VueWrapper | undefined
  beforeEach(() => {
    get.mockReset()
    get.mockImplementation(respond)
  })
  afterEach(() => wrapper?.unmount())

  it('applies each card and clears incompatible filters', async () => {
    wrapper = await mountPage()
    const selects = wrapper.findAllComponents({ name: 'USelectMenu' })
    selects[0]!.vm.$emit('update:modelValue', 'hygiene')
    selects[1]!.vm.$emit('update:modelValue', 'done')
    selects[2]!.vm.$emit('update:modelValue', 'high')
    await flushPromises()
    const cards = wrapper.findAll('button[data-recall-card]')
    expect(cards).toHaveLength(4)
    for (const [index, card] of cards.entries()) {
      await card.trigger('click')
      await flushPromises()
      expect(card.attributes('aria-pressed')).toBe('true')
      expect(cards.filter(c => c.attributes('aria-pressed') === 'true')).toHaveLength(1)
      const query = lastListQuery()
      expect(query.get('status')).toBe('to_call')
      expect(query.has('reason')).toBe(false)
      expect(query.has('priority')).toBe(false)
      expect(query.has('patient_id')).toBe(false)
      expect(query.has('due_from')).toBe(index === 0)
      expect(query.has('due_to')).toBe(index === 0)
      expect(query.has('month')).toBe(index === 1 || index === 3)
      expect(query.has('overdue')).toBe(index === 2)
    }
    selects[0]!.vm.$emit('update:modelValue', 'checkup')
    await flushPromises()
    expect(cards.every(c => c.attributes('aria-pressed') === 'false')).toBe(true)
  })

  it('keeps conversion below the four contact cards', async () => {
    wrapper = await mountPage()
    expect(wrapper.findAll('button[data-recall-card]')).toHaveLength(4)
    expect(wrapper.find('[data-recall-conversion]').text()).toContain('recalls.conversionMonth')
    expect(wrapper.findComponent({ name: 'UCard' }).exists()).toBe(false)
  })

  it('shows closed only for All', async () => {
    wrapper = await mountPage()
    const status = wrapper.findAllComponents({ name: 'USelectMenu' })[1]!
    const toggle = wrapper.findAllComponents({ name: 'USwitch' })[0]!
    expect(toggle.props('disabled')).toBe(true)
    status.vm.$emit('update:modelValue', '__any__')
    await flushPromises()
    expect(toggle.props('disabled')).toBe(false)
    expect(lastListQuery().get('exclude_closed')).toBe('true')
    toggle.vm.$emit('update:modelValue', true)
    await flushPromises()
    expect(lastListQuery().has('exclude_closed')).toBe(false)
    status.vm.$emit('update:modelValue', 'done')
    await flushPromises()
    expect(toggle.props('disabled')).toBe(true)
    expect(lastListQuery().get('status')).toBe('done')
    expect(lastListQuery().has('exclude_closed')).toBe(false)
  })

  it('distinguishes no data from zero conversions', () => {
    expect(formatConversion(null)).toBe('–')
    expect(formatConversion(0)).toBe('0%')
    expect(formatConversion(0.6667)).toBe('67%')
  })

  it('starts with the call queue and keeps individual filters available', async () => {
    wrapper = await mountPage()
    const status = wrapper.findAllComponents({ name: 'USelectMenu' })[1]!
    expect(status.props('modelValue')).toBe('to_call')
    expect(lastListQuery().get('status')).toBe('to_call')
    status.vm.$emit('update:modelValue', 'contacted_declined')
    await flushPromises()
    expect(lastListQuery().get('status')).toBe('contacted_declined')
    status.vm.$emit('update:modelValue', '__any__')
    await flushPromises()
    expect(lastListQuery().has('status')).toBe(false)
  })

  it('ignores the month while showing overdue calls and allows clearing it', async () => {
    wrapper = await mountPage()
    const month = wrapper.findComponent({ name: 'MonthPickerDropdown' })
    const toggle = wrapper.findAllComponents({ name: 'USwitch' })[1]!
    const initial = lastListQuery().get('month')
    expect(initial).toBeTruthy()
    toggle.vm.$emit('update:modelValue', true)
    await flushPromises()
    expect(lastListQuery().get('overdue')).toBe('true')
    expect(month.props('modelValue')).toBe('')
    expect(month.props('disabled')).toBe(true)
    expect(lastListQuery().has('month')).toBe(false)
    toggle.vm.$emit('update:modelValue', false)
    await flushPromises()
    expect(lastListQuery().get('month')).toBe(initial)
    expect(month.props('modelValue')).toBe(initial)
    month.vm.$emit('update:modelValue', '')
    await flushPromises()
    expect(lastListQuery().has('month')).toBe(false)
  })

  it('shows a pager and the total, and reaches the last recall of the month', async () => {
    wrapper = await mountPage()

    expect(lastListQuery().get('page')).toBe('1')
    const p = pager(wrapper)
    expect(p.exists()).toBe(true)
    expect(p.props('total')).toBe(TOTAL)
    const size = Number(p.props('itemsPerPage'))
    expect(Number(lastListQuery().get('page_size'))).toBe(size)
    expect(wrapper.text()).toContain(`recalls.showingRange:${JSON.stringify({ from: 1, to: size, total: TOTAL })}`)

    const lastPage = Math.ceil(TOTAL / size)
    p.vm.$emit('update:page', lastPage)
    await flushPromises()
    expect(lastListQuery().get('page')).toBe(String(lastPage))
    const items = wrapper.findComponent({ name: 'RecallList' }).props('items') as Array<{ patient: { first_name: string } }>
    expect(items.at(-1)!.patient.first_name).toBe('P119')
    expect(wrapper.text()).toContain(
      `recalls.showingRange:${JSON.stringify({ from: (lastPage - 1) * size + 1, to: TOTAL, total: TOTAL })}`
    )
  })

  it('returns to page 1 when a filter changes', async () => {
    wrapper = await mountPage()
    pager(wrapper).vm.$emit('update:page', 2)
    await flushPromises()
    expect(lastListQuery().get('page')).toBe('2')

    const calls = listCalls().length
    // Filters in order: reason, status, priority.
    await wrapper.findAllComponents({ name: 'USelectMenu' })[1]!.vm.$emit('update:modelValue', 'done')
    await flushPromises()

    expect(listCalls().length).toBe(calls + 1)
    expect(lastListQuery().get('page')).toBe('1')
    expect(lastListQuery().get('status')).toBe('done')
  })

  it('re-reads the current page and the stats after a row action', async () => {
    wrapper = await mountPage()
    const list = () => wrapper!.findComponent({ name: 'RecallList' })

    // Page 1: the row stays in the queue and the last attempt is refreshed.
    let before = get.mock.calls.length
    list().vm.$emit('changed', { id: 'r-0', status: 'contacted_no_answer' })
    await flushPromises()
    let after = get.mock.calls.slice(before).map(c => c[0] as string)
    expect(after.filter(u => !u.includes('/stats/')).length).toBe(1)
    expect(after.some(u => u.includes('/stats/dashboard'))).toBe(true)
    // Quiet reload: the rows stay mounted (no skeleton).
    expect(list().props('isLoading')).toBe(false)

    // Page 2: the reload stays on the page being worked.
    pager(wrapper).vm.$emit('update:page', 2)
    await flushPromises()
    before = get.mock.calls.length
    list().vm.$emit('changed', { id: 'r-50', status: 'contacted_no_answer' })
    await flushPromises()
    after = get.mock.calls.slice(before).map(c => c[0] as string)
    expect(after.filter(u => !u.includes('/stats/')).length).toBe(1)
    expect(lastListQuery().get('page')).toBe('2')
  })
})
