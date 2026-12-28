// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { readFileSync, readdirSync } from 'node:fs'
import { resolve } from 'node:path'

/**
 * The reminder row on the notification settings page reads as one
 * sentence ("Send [24] [hours before]", "Send [1] [open day before] at
 * [10:00]") built from these keys, for every clinic. They shipped in
 * English in twelve locales (#1913). `locale-parity.test.ts` only checks key
 * sets, placeholders and plural shape; this guard fails when one of them
 * is identical to English.
 */

const LOCALES_DIR = resolve(__dirname, '../../i18n/locales')

const KEYS = [
  'sendPrefix',
  'byHours',
  'byOpenDays',
  'atClinicTime',
  'atClinicTimeLabel',
  'fallbackToggle',
  'fallbackIntro'
].map(k => `notifications.${k}`)

type Tree = Record<string, unknown>

function lookup(tree: Tree, path: string): unknown {
  return path.split('.').reduce<unknown>((node, part) => (node as Tree | undefined)?.[part], tree)
}

function load(file: string): Tree {
  return JSON.parse(readFileSync(resolve(LOCALES_DIR, file), 'utf-8')) as Tree
}

describe('reminder timing translations', () => {
  const en = load('en.json')
  // Overlay locales (pt-BR) carry deltas only and fall back to their base.
  const locales = readdirSync(LOCALES_DIR)
    .filter(f => /^[a-z]{2}\.json$/.test(f) || f === 'zh-CN.json')
    .filter(f => f !== 'en.json')
    .map(f => f.replace('.json', ''))

  it('covers the base locales', () => {
    expect(locales.length).toBeGreaterThanOrEqual(13)
    for (const key of KEYS) expect(typeof lookup(en, key), key).toBe('string')
  })

  for (const locale of locales) {
    it(`${locale}: no reminder timing string is left in English`, () => {
      const xx = load(`${locale}.json`)
      const leftovers = KEYS.filter(key => lookup(xx, key) === lookup(en, key))
      expect(leftovers, `${locale}.json still holds English for:\n${leftovers.join('\n')}`).toEqual([])
    })
  }
})
