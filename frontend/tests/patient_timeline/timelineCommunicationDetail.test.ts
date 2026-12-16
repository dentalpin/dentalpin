import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import PatientTimeline from '#module-layers/patient_timeline/frontend/components/patient/PatientTimeline.vue'
import notificationsSlots from '#module-layers/notifications/frontend/plugins/slots.client'
import { resolveSlot } from '~~/app/composables/useModuleSlots'

/**
 * #1611: a communication entry of the patient timeline can be opened. The
 * timeline only passes `source_table`/`source_id` to the
 * `patient.timeline.entryDetail` slot; the notifications module answers it
 * (permission `notifications.logs.read`) with a slideover.
 */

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

const { allowed, apiGet } = vi.hoisted(() => ({
  allowed: { logs: true },
  apiGet: vi.fn()
}))

mockNuxtImport('useI18n', () => () => ({
  t: (key: string, params: Record<string, unknown> = {}) =>
    (lookup(key) ?? key).replace(/\{(\w+)\}/g, (_, name: string) => String(params[name])),
  te: (key: string) => lookup(key) !== undefined,
  locale: ref('en')
}))
mockNuxtImport('usePermissions', () => () => ({
  can: (permission: string) => permission === 'notifications.logs.read' ? allowed.logs : true
}))
mockNuxtImport('useProfessionals', () => () => ({
  professionals: ref([{ id: 'p1' }]),
  fetchProfessionals: vi.fn(),
  getProfessionalById: () => null,
  getProfessionalFullName: () => ''
}))
mockNuxtImport('useApi', () => () => ({ get: apiGet, post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
mockNuxtImport('useCurrency', () => () => ({ format: (n: number) => String(n) }))

const MESSAGE_ID = '11111111-1111-4111-8111-111111111111'

const entry = {
  id: 'e1',
  event_type: 'notification.sent',
  event_category: 'communication',
  source_table: 'communication_messages',
  source_id: MESSAGE_ID,
  title: 'Email enviado: appointment_confirmation',
  description: null,
  occurred_at: new Date().toISOString(),
  created_by: null,
  event_data: { channel: 'email', template_key: 'appointment_confirmation' }
}

const detail = {
  id: MESSAGE_ID,
  channel: 'email',
  direction: 'outbound',
  message_kind: 'template',
  recipient: 'patient@example.test',
  patient_id: null,
  template_key: 'appointment_confirmation',
  subject: 'Your appointment',
  status: 'sent',
  status_reason: null,
  error_message: null,
  attempts: 1,
  max_attempts: 5,
  next_attempt_at: null,
  provider: 'email',
  sent_manually: false,
  created_at: new Date().toISOString(),
  sent_at: new Date().toISOString(),
  delivered_at: null,
  read_at: null,
  triggered_by_event: 'appointment.scheduled',
  triggered_by_user_name: null,
  content: {
    kind: 'email',
    html: '<p>Hello <script>alert(1)</script>Alex</p>',
    text: 'Hello Alex',
    rerendered: true
  },
  content_unavailable_reason: null
}

beforeEach(async () => {
  // Client plugins do not run in the test environment: run the module's own
  // slot registrations, so the test exercises the real permission + condition.
  const nuxtApp = useNuxtApp()
  await nuxtApp.runWithContext(() => (notificationsSlots as unknown as (app: unknown) => unknown)(nuxtApp))
  allowed.logs = true
  apiGet.mockReset()
  apiGet.mockResolvedValue({ data: detail })
  vi.stubGlobal('usePatientTimeline', () => ({
    entries: ref([entry]),
    total: ref(1),
    hasMore: ref(false),
    selectedCategory: ref(null),
    isLoading: ref(false),
    isLoadingMore: ref(false),
    categoryOptions: ref([]),
    loadMore: vi.fn(),
    setCategory: vi.fn(),
    getEventIcon: () => 'i-lucide-circle',
    getCategoryColor: () => 'neutral',
    isHighImpact: () => false,
    isLowImpact: () => true
  }))
})

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

async function mountTimeline() {
  const wrapper = await mountSuspended(PatientTimeline, { props: { patientId: 'pt1' }, attachTo: document.body })
  await flushPromises()
  return wrapper
}

describe('communication entry detail (#1611)', () => {
  it('registers the notifications slot for communication messages only', () => {
    const can = () => true
    expect(resolveSlot('patient.timeline.entryDetail', { sourceTable: 'communication_messages' }, { can })).toHaveLength(1)
    expect(resolveSlot('patient.timeline.entryDetail', { sourceTable: 'appointments' }, { can })).toHaveLength(0)
    expect(resolveSlot('patient.timeline.entryDetail', { sourceTable: 'communication_messages' }, { can: () => false })).toHaveLength(0)
  })

  it('opens the message details when the entry is clicked', async () => {
    const wrapper = await mountTimeline()
    const card = wrapper.find('[role="button"]')
    expect(card.exists()).toBe(true)
    expect(apiGet).not.toHaveBeenCalledWith(expect.stringContaining('/notifications/messages/'))

    await card.trigger('click')
    // The details are an async component: its first load can pass the default 1 s on CI.
    await vi.waitFor(() => expect(document.body.textContent).toContain('Message details'), { timeout: 5000 })
    await flushPromises()

    expect(apiGet).toHaveBeenCalledWith(`/api/v1/notifications/messages/${MESSAGE_ID}`)
    const body = document.body.textContent ?? ''
    expect(body).toContain('patient@example.test')
    expect(body).toContain('Content regenerated from the template')
    const frame = document.body.querySelector('iframe')
    expect(frame).not.toBeNull()
    expect(frame!.getAttribute('sandbox')).toBe('')
    expect(frame!.getAttribute('srcdoc')).not.toContain('<script')
    expect(document.body.querySelector('pre')?.textContent).toBe('Hello Alex')
    wrapper.unmount()
  })

  it('is not clickable without the notifications logs permission', async () => {
    allowed.logs = false
    const wrapper = await mountTimeline()
    expect(wrapper.find('[role="button"]').exists()).toBe(false)
    await wrapper.find('.ms-2').trigger('click')
    await flushPromises()
    expect(apiGet).not.toHaveBeenCalledWith(expect.stringContaining('/notifications/messages/'))
    expect(document.body.textContent).not.toContain('Message details')
    wrapper.unmount()
  })
})
