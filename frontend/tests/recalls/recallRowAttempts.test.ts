import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import RecallRow from '../../module_layers/recalls/frontend/components/RecallRow.vue'

// #1427: the call-list row only showed "N Log attempt". The channel,
// outcome and note logged through LogAttemptForm were never read back.
// The row now expands to list GET /recalls/{id}/attempts and re-reads it
// after a new attempt is logged.

const { get, post } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(async () => ({ data: {} }))
}))
mockNuxtImport('useApi', () => () => ({ get, post, put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params?: Record<string, unknown>) =>
    params ? `${key}:${JSON.stringify(params)}` : key,
  locale: ref('en'),
  locales: ref([]),
  setLocale: vi.fn()
}))
mockNuxtImport('useClinic', () => () => ({ currentClinic: ref({ timezone: 'Europe/Madrid' }) }))

// CI runs without module layers, so the layer composable is not
// auto-imported there; this stub hits the same mocked useApi URLs as the
// real one (which is used instead when the layers are registered).
vi.stubGlobal('useRecalls', () => ({
  get: (id: string) => get(`/api/v1/recalls/${id}`),
  listAttempts: (id: string) => get(`/api/v1/recalls/${id}/attempts`, { errorToast: false }),
  logAttempt: (id: string, payload: unknown) =>
    post(`/api/v1/recalls/${id}/attempts`, payload, { errorToast: false }),
  snooze: vi.fn(),
  cancel: vi.fn(),
  markDone: vi.fn()
}))
afterAll(() => vi.unstubAllGlobals())

const recall = {
  id: 'r-1',
  clinic_id: 'c-1',
  patient_id: 'p-1',
  due_month: '2026-12-01',
  reason: 'hygiene',
  priority: 'normal',
  status: 'contacted_no_answer',
  contact_attempt_count: 1,
  created_at: '2026-11-01T00:00:00Z',
  updated_at: '2026-12-04T09:00:00Z',
  patient: {
    id: 'p-1',
    first_name: 'Ana',
    last_name: 'García',
    phone: '600000000',
    do_not_contact: false,
    status: 'active'
  }
}

const first = {
  id: 'a-1',
  recall_id: 'r-1',
  attempted_at: '2026-12-04T09:44:29Z',
  attempted_by: 'u-1',
  attempted_by_name: 'Laura Recepción',
  channel: 'phone',
  outcome: 'no_answer',
  note: 'Call back after 18:00'
}
const second = {
  ...first,
  id: 'a-2',
  attempted_at: '2026-12-04T19:01:00Z',
  attempted_by_name: null,
  channel: 'whatsapp',
  outcome: 'voicemail',
  note: null
}

let attemptRows: unknown[] = []
beforeEach(() => {
  attemptRows = [first]
  get.mockReset()
  get.mockImplementation(async (url: string) => {
    if (url.endsWith('/attempts')) return { data: attemptRows }
    return { data: { ...recall, contact_attempt_count: attemptRows.length } }
  })
  post.mockClear()
})

const attemptCalls = () => get.mock.calls.filter(([url]) => String(url).endsWith('/attempts'))

// Registered both ways: as a stub (layers linked) and as a global component
// (CI, no module layers).
const LogAttemptFormStub = defineComponent({
  name: 'LogAttemptForm',
  props: ['recallId'],
  emits: ['logged', 'cancel'],
  setup: () => () => h('div', { 'data-stub': 'LogAttemptForm' })
})

async function mountRow() {
  return mountSuspended(RecallRow, {
    props: { recall } as never,
    global: {
      components: { LogAttemptForm: LogAttemptFormStub },
      stubs: { LogAttemptForm: LogAttemptFormStub, UModal: { template: '<div><slot name="body" /></div>' } }
    }
  })
}

describe('RecallRow attempt log (#1427)', () => {
  it('makes month-only rows explicit and shows exact due days', async () => {
    const w = await mountRow()
    expect(w.text()).toContain('recalls.monthWithoutDay:')
    await w.setProps({ recall: { ...recall, due_date: '2026-12-29' } } as never)
    expect(w.text()).not.toContain('recalls.monthWithoutDay:')
    expect(w.text()).toContain('Dec 29')
    w.unmount()
  })

  it('loads the attempts only when the row is expanded and lists them', async () => {
    const w = await mountRow()
    await flushPromises()
    expect(attemptCalls()).toHaveLength(0)
    expect(w.find('[data-testid="recall-attempts"]').exists()).toBe(false)

    const toggle = w.find('[data-testid="recall-attempts-toggle"]')
    expect(toggle.text()).toContain('recalls.attempts.toggle:{"count":1}')
    await toggle.trigger('click')
    await flushPromises()

    expect(attemptCalls()).toHaveLength(1)
    expect(attemptCalls()[0]![0]).toBe('/api/v1/recalls/r-1/attempts')
    const rows = w.findAll('[data-testid="recall-attempt"]')
    expect(rows).toHaveLength(1)
    const text = rows[0]!.text()
    expect(text).toContain('Laura Recepción')
    expect(text).toContain('recalls.channel.phone')
    expect(text).toContain('recalls.outcome.no_answer')
    expect(text).toContain('Call back after 18:00')
    expect(toggle.attributes('aria-expanded')).toBe('true')
  })

  it('re-reads the open log after a new attempt is logged', async () => {
    const w = await mountRow()
    await w.find('[data-testid="recall-attempts-toggle"]').trigger('click')
    await flushPromises()
    expect(attemptCalls()).toHaveLength(1)

    attemptRows = [second, first]
    w.findComponent({ name: 'LogAttemptForm' }).vm.$emit('logged', second)
    await flushPromises()

    expect(attemptCalls()).toHaveLength(2)
    const rows = w.findAll('[data-testid="recall-attempt"]')
    expect(rows).toHaveLength(2)
    expect(rows[0]!.text()).toContain('recalls.channel.whatsapp')
    expect(rows[0]!.text()).toContain('recalls.outcome.voicemail')
    // No resolvable user name (user row gone): a label, not a raw UUID.
    expect(rows[0]!.text()).toContain('recalls.attempts.unknownUser')
  })

  it('re-reads the log each time the row is expanded', async () => {
    const w = await mountRow()
    const toggle = w.find('[data-testid="recall-attempts-toggle"]')
    await toggle.trigger('click')
    await flushPromises()
    await toggle.trigger('click')
    expect(w.find('[data-testid="recall-attempts"]').exists()).toBe(false)
    await toggle.trigger('click')
    await flushPromises()
    expect(attemptCalls()).toHaveLength(2)
  })

  it('shows an inline error when the attempts cannot be loaded', async () => {
    get.mockImplementation(async (url: string) => {
      if (url.endsWith('/attempts')) throw new Error('boom')
      return { data: recall }
    })
    const w = await mountRow()
    await w.find('[data-testid="recall-attempts-toggle"]').trigger('click')
    await flushPromises()
    expect(w.find('[data-testid="recall-attempts"]').text()).toContain('recalls.attempts.loadError')
  })
})
