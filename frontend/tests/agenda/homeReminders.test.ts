import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import Panel from '#module-layers/agenda/frontend/components/home/UnconfirmedPanel.vue'
import { useHomeAgenda } from '#module-layers/agenda/frontend/composables/useHomeAgenda'
import { useDraftSequence } from '#module-layers/whatsapp_manual/frontend/composables/useDraftSequence'

const { get, post, raw, transition, can, add } = vi.hoisted(() => ({
  get: vi.fn(), post: vi.fn(), raw: vi.fn(), transition: vi.fn(), can: vi.fn(), add: vi.fn()
}))
mockNuxtImport('useApi', () => () => ({ get, post, raw }))
mockNuxtImport('usePermissions', () => () => ({ can }))
mockNuxtImport('useToast', () => () => ({ add }))
mockNuxtImport('useClinicState', () => () => ({ currentClinic: ref({ timezone: 'Europe/Madrid' }) }))

beforeEach(() => {
  vi.resetAllMocks()
  can.mockReturnValue(true)
  vi.stubGlobal('useAppointments', () => ({ transition }))
  vi.stubGlobal('useHomeAgenda', () => ({
    laterDay: ref('2026-06-15'),
    tomorrowUnconfirmed: ref(['a', 'b'].map(id => ({ id, start_time: '2026-06-15T12:00:00' }))),
    tomorrowLoaded: ref(true),
    removeTomorrowUnconfirmed: vi.fn(),
    fetchTomorrowUnconfirmed: vi.fn()
  }))
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it.each(['15', '16', null])('Friday to first opening, holiday or missing calendar (%s)', async (day) => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-06-12T10:00:00Z'))
  if (day) {
    raw.mockResolvedValueOnce({ ok: true, json: async () => ({ data: { ranges: [
      { state: 'clinic_closed', start: '2026-06-13T00:00:00' },
      { state: 'open', start: '2026-06-' + day + 'T09:00:00' }
    ] } }) })
  } else raw.mockRejectedValueOnce({ statusCode: 404 })
  get.mockResolvedValueOnce({ data: [] })
  let agenda!: ReturnType<typeof useHomeAgenda>
  await mountSuspended(defineComponent({
    setup() {
      agenda = useHomeAgenda()
      return () => h('div')
    }
  }))
  await agenda.fetchTomorrowUnconfirmed()
  expect(raw.mock.calls[0]?.[0]).toContain('start=2026-06-13&end=2026-06-19')
  expect(get.mock.calls[0]?.[0]).toContain('start_date=2026-06-' + (day ?? '13'))
})

async function panel(channels = ['whatsapp', 'email']) {
  post.mockResolvedValueOnce({ data: { channels, contacts: { a: { whatsapp: true, email: true, phone: true } } } })
  const wrapper = await mountSuspended(Panel, { global: { stubs: {
    SectionCard: { template: '<div><slot /></div>' },
    ListRow: { template: '<div><slot name="subtitle" /><slot name="actions" /></div>' },
    UCheckbox: { props: ['modelValue'], template: '<input type="checkbox" :checked="modelValue === true" @change="$emit(\'update:modelValue\', true)">' },
    USelect: { props: ['items'], template: '<select @change="$emit(\'update:modelValue\', $event.target.value)"><option v-for="i in items" :key="i.value">{{ i.value }}</option></select>' },
    UButton: { template: '<button><slot /></button>' }
  } } })
  await flushPromises()
  return wrapper
}

it.each(['whatsapp', 'email', 'auto', 'confirm'])('applies %s and retains skipped rows', async (action) => {
  const wrapper = await panel()
  expect(wrapper.findAll('li')[0]?.findAll('[role="img"]')).toHaveLength(3)
  expect(wrapper.findAll('li')[1]?.findAll('[role="img"]')).toHaveLength(0)
  expect(post).toHaveBeenCalledTimes(1)
  await wrapper.get('input').setValue(true)
  await wrapper.get('select').setValue(action)
  post.mockResolvedValueOnce({ data: { prepared: ['a'], skipped: { b: 'consent' } } })
  transition.mockResolvedValueOnce({}).mockRejectedValueOnce(new Error())
  await wrapper.get('button').trigger('click')
  await flushPromises()
  if (action === 'confirm') {
    expect(transition).toHaveBeenCalledWith('a', 'confirmed')
    expect(transition).toHaveBeenCalledWith('b', 'confirmed')
  } else {
    expect(post).toHaveBeenLastCalledWith('/api/v1/notifications/appointment-reminders', {
      appointment_ids: ['a', 'b'], channels: action === 'auto' ? null : [action]
    }, expect.anything())
  }
  expect(wrapper.findAll('li input').map(el => (el.element as HTMLInputElement).checked)).toEqual([false, true])
  expect(add).toHaveBeenCalled()
})

it('hides unavailable channels and skips preview without send permission', async () => {
  const first = await panel(['email'])
  expect(first.get('select').text()).not.toContain('whatsapp')
  can.mockImplementation(permission => permission !== 'notifications.send')
  const second = await panel()
  expect(second.get('select').text()).toBe('confirm')
  expect(post).toHaveBeenCalledTimes(1)
})

it('requires explicit confirmation on return and stops on No', async () => {
  const action = vi.fn()
  const tray = vi.fn().mockResolvedValueOnce({ data: { enabled: true, total: 2, items: [{ id: 'a' }] } })
    .mockResolvedValueOnce({ data: { enabled: true, total: 1, items: [{ id: 'b' }] } })
  const open = vi.fn().mockResolvedValue({ data: 'about:blank' })
  vi.spyOn(window, 'open').mockReturnValue({ location: { replace: vi.fn() } } as unknown as Window)
  let flow!: ReturnType<typeof useDraftSequence>
  const wrapper = await mountSuspended(defineComponent({
    setup() {
      flow = useDraftSequence({ action, tray, open } as unknown as Parameters<typeof useDraftSequence>[0], vi.fn(), vi.fn())
      return () => h('div')
    }
  }))
  await flow.advance(false)
  window.dispatchEvent(new Event('focus'))
  expect(flow.asking.value).toBe(true)
  expect(action).not.toHaveBeenCalled()
  await flow.advance(true)
  expect(action).toHaveBeenCalledWith('mark_sent', ['a'])
  expect(open).toHaveBeenLastCalledWith('b')
  expect(flow.position.value).toBe(2)
  window.dispatchEvent(new Event('focus'))
  flow.stop()
  await flow.advance(true)
  expect(action).toHaveBeenCalledTimes(1)
  wrapper.unmount()
})
