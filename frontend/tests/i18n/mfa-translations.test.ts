// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { readFileSync, readdirSync } from 'node:fs'
import { resolve } from 'node:path'

/**
 * The two-factor sign-in step, profile enrolment and clinic MFA policy page
 * shipped with English copies in ten locales (#1735). `locale-parity.test.ts`
 * only checks key sets and placeholders; this guard fails when an `mfa.*`
 * value is identical to English while Spanish differs (so the string is
 * translatable, not a brand or code).
 *
 * Genuine cognates are listed in ALLOWED_SAME_AS_ENGLISH as `locale:key`
 * with the reason; anything else must be translated.
 */

const LOCALES_DIR = resolve(__dirname, '../../i18n/locales')

const ALLOWED_SAME_AS_ENGLISH = new Set([
  'de:mfa.mode.optional' // "Optional" is the German word
])

type Tree = Record<string, unknown>

function flatten(obj: Tree, prefix = ''): Map<string, string> {
  const out = new Map<string, string>()
  for (const [k, v] of Object.entries(obj)) {
    const path = prefix ? `${prefix}.${k}` : k
    if (v !== null && typeof v === 'object') {
      for (const [ck, cv] of flatten(v as Tree, path)) out.set(ck, cv)
    } else {
      out.set(path, String(v))
    }
  }
  return out
}

function load(file: string): Map<string, string> {
  return flatten(JSON.parse(readFileSync(resolve(LOCALES_DIR, file), 'utf-8')) as Tree)
}

describe('mfa translations', () => {
  const en = load('en.json')
  const es = load('es.json')
  const locales = readdirSync(LOCALES_DIR)
    .filter(f => f.endsWith('.json') && f !== 'en.json' && f !== 'es.json')
    .map(f => f.replace('.json', ''))

  it('covers the mfa keys and the non-es/en locales', () => {
    expect([...en.keys()].filter(k => k.startsWith('mfa.')).length).toBeGreaterThanOrEqual(30)
    expect(locales.length).toBeGreaterThanOrEqual(10)
  })

  for (const locale of locales) {
    it(`${locale}: no two-factor string is left in English`, () => {
      const xx = load(`${locale}.json`)
      const leftovers = [...en.keys()].filter(
        key => key.startsWith('mfa.')
          && xx.get(key) === en.get(key)
          && es.get(key) !== en.get(key)
          && !ALLOWED_SAME_AS_ENGLISH.has(`${locale}:${key}`)
      )
      expect(
        leftovers,
        `${locale}.json still holds English for:\n${leftovers.join('\n')}\n(translate, or allowlist a true cognate)`
      ).toEqual([])
    })
  }
})
