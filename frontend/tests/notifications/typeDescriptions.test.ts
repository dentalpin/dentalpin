// @vitest-environment node
import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

type Messages = { notifications?: { types?: Record<string, string> } }
const root = resolve(__dirname, '../../i18n/locales')
function descriptionsFor(file: string) {
  const messages = JSON.parse(readFileSync(resolve(root, file), 'utf8')) as Messages
  return messages.notifications?.types
}

const channel = /e-?mail|correo electrónico|whatsapp|\bsms\b|بريد|ایمیل|邮件|மின்னஞ்சல்|ఈమెయిల్|ईमेल/i

describe('notification type descriptions', () => {
  for (const file of readdirSync(root).filter(name => name.endsWith('.json'))) {
    it(`describes the event without promising a delivery channel in ${file}`, () => {
      const base = file === 'pt-BR.json' ? descriptionsFor('pt.json') : undefined
      const types = { ...base, ...descriptionsFor(file) }
      const descriptions = Object.keys(types).filter(key => key.endsWith('_desc'))
      expect(descriptions).toContain('appointment_confirmation_desc')
      for (const key of descriptions) {
        expect(types[key], key).not.toMatch(channel)
      }
    })
  }
})
