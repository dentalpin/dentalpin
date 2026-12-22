import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import KapsoSettingsPage from '#module-layers/whatsapp_kapso/frontend/components/KapsoSettingsPage.vue'

// #1680: the page posted `locale: 'es'` for every mapped template and sent
// every test message as `language: 'es'`, so an English (en_US) template was
// stored under Spanish and never used. Both now carry the picked template's
// own language.

const BASE = '/api/v1/whatsapp_kapso'
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
mockNuxtImport('useApi', () => () => ({ get, post, put: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))

beforeEach(() => {
  get.mockReset()
  post.mockReset()
  get.mockResolvedValue({ data: null })
  post.mockImplementation(async (url: string) => {
    if (url === `${BASE}/templates/sync`) {
      return { data: [{ name: 'appt_reminder_en', language: 'en_US', status: 'approved', category: 'UTILITY', synced_at: null }] }
    }
    if (url === `${BASE}/templates/map`) {
      return { data: { notification_type: 'appointment_reminder', template_name: 'appt_reminder_en', template_language: 'en_US', locale: 'en', status: 'approved' } }
    }
    return { data: { success: true, error: null } }
  })
})

const bodyOf = (url: string) => post.mock.calls.find(([u]) => u === url)?.[1]

describe('Kapso template language (#1680)', () => {
  it('maps and tests a template in its own language', async () => {
    const wrapper = await mountSuspended(KapsoSettingsPage)
    await flushPromises()
    const button = (icon: string) =>
      wrapper.findAllComponents({ name: 'UButton' }).find(b => b.props('icon') === icon)!.find('button')
    await button('i-lucide-refresh-cw').trigger('click')
    await flushPromises()

    // [0] notification type, [1] mapping template, [2] test template.
    const selects = wrapper.findAllComponents({ name: 'USelect' })
    selects[1]!.vm.$emit('update:modelValue', 'appt_reminder_en|en_US')
    selects[2]!.vm.$emit('update:modelValue', 'appt_reminder_en|en_US')
    wrapper.findAllComponents({ name: 'UInput' }).at(-1)!.vm.$emit('update:modelValue', '+15550001111')
    await flushPromises()

    await button('i-lucide-link').trigger('click')
    await button('i-lucide-send').trigger('click')
    await flushPromises()

    expect(bodyOf(`${BASE}/templates/map`)).toEqual({
      notification_type: 'appointment_reminder',
      template_name: 'appt_reminder_en',
      template_language: 'en_US'
    })
    expect(bodyOf(`${BASE}/test`)).toEqual({
      to_number: '+15550001111',
      template_name: 'appt_reminder_en',
      language: 'en_US'
    })
    wrapper.unmount()
  })
})
