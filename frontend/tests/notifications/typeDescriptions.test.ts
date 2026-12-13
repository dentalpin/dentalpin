import { describe, expect, it } from 'vitest'

type Messages = { notifications?: { types?: Record<string, string> } }
const locales = import.meta.glob<Messages>('../../i18n/locales/*.json', { eager: true, import: 'default' })
const channel = /e-?mail|correo electrónico|whatsapp|\bsms\b|بريد|ایمیل|邮件|மின்னஞ்சல்|ఈమెయిల్|ईमेल/i

describe('notification type descriptions', () => {
  for (const [file, messages] of Object.entries(locales)) {
    it(`describes the event without promising a delivery channel in ${file}`, () => {
      const base = file.endsWith('/pt-BR.json') ? locales['../../i18n/locales/pt.json'] : undefined
      const types = { ...base?.notifications?.types, ...messages.notifications?.types }
      const descriptions = Object.keys(types).filter(key => key.endsWith('_desc'))
      expect(descriptions).toContain('appointment_confirmation_desc')
      for (const key of descriptions) {
        expect(types[key], key).not.toMatch(channel)
      }
    })
  }
})
