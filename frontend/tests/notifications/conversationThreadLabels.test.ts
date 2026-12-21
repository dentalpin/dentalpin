import { mockNuxtImport, mountSuspended } from '@nuxt/test-utils/runtime'
import { afterAll, describe, expect, it, vi } from 'vitest'
import ConversationThread from '#module-layers/notifications/frontend/components/ConversationThread.vue'

/**
 * #1758: the WhatsApp conversation card printed the raw message status
 * ("delivered", "received") and, for template sends (which store no
 * text), the internal template key ("appointment_reminder").
 */
const { get } = vi.hoisted(() => ({
  get: vi.fn(async (path: string) => {
    if (path.endsWith('/notifications/channels')) {
      return { data: { available: ['whatsapp'], whatsapp_session_available: false } }
    }
    const base = {
      channel: 'whatsapp',
      message_kind: 'template',
      sent_manually: false,
      subject: null,
      error_message: null,
      created_at: '2026-12-01T10:00:00Z',
      sent_at: null,
      delivered_at: null,
      read_at: null
    }
    return {
      data: [
        { ...base, id: 'm1', direction: 'outbound', status: 'delivered', body_text: null, template_key: 'appointment_reminder' },
        { ...base, id: 'm2', direction: 'outbound', status: 'sent', body_text: null, template_key: 'clinic_custom_key' },
        { ...base, id: 'm3', direction: 'inbound', message_kind: 'session', status: 'received', body_text: 'OK gracias', template_key: '' }
      ]
    }
  })
}))

mockNuxtImport('useApi', () => () => ({ get, post: vi.fn(), patch: vi.fn(), del: vi.fn(), raw: vi.fn() }))

async function bubbles() {
  const wrapper = await mountSuspended(ConversationThread, { props: { ctx: { patient: { id: 'p1' } } } })
  await vi.waitFor(() => expect(wrapper.findAll('li')).toHaveLength(3))
  // Each bubble: the message line, then the "<status> · <time>" footer.
  return wrapper.findAll('li').map((li) => {
    const [text, footer] = li.findAll('div > div').map(d => d.text().replace(/\s+/g, ' '))
    return `${text} | ${footer}`
  })
}

describe('ConversationThread labels (#1758)', () => {
  afterAll(async () => {
    await useNuxtApp().$i18n.setLocale('en')
  })

  it('translates the status and names the template type', async () => {
    await useNuxtApp().$i18n.setLocale('es')
    const [reminder, custom, reply] = await bubbles()
    expect(reminder).toMatch(/^Recordatorio de cita \| Entregado · /)
    expect(custom).toMatch(/^clinic_custom_key \| Enviado · /)
    expect(reply).toMatch(/^OK gracias \| Recibido · /)
  })

  it('falls back through the locale chain (pt-BR has no own labels)', async () => {
    await useNuxtApp().$i18n.setLocale('pt-BR')
    const [reminder, , reply] = await bubbles()
    expect(reminder).toMatch(/^Lembrete de consulta \| Entregue · /)
    expect(reply).toMatch(/^OK gracias \| Recebido · /)
  })
})
