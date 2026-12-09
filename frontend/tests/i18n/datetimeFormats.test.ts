import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { createI18n } from 'vue-i18n'
import i18nConfig from '../../i18n/i18n.config'

// vue-i18n's d(value, 'short') formats with Intl.DateTimeFormat(locale, options),
// so the named format's options decide the calendar and the digits.
const config = i18nConfig()
const formats = config.datetimeFormats as Record<string, { short: Intl.DateTimeFormatOptions }>

// Locale codes the host app ships (`i18n.locales` in nuxt.config.ts).
const configuredLocales = [
  ...readFileSync(resolve(__dirname, '../../nuxt.config.ts'), 'utf-8').matchAll(/\{\s*code:\s*'([^']+)'/g)
].map(m => m[1]!)

describe('datetimeFormats', () => {
  it('formats fa short dates in the Gregorian calendar with Latin digits', () => {
    const date = new Date(2026, 11, 1, 12, 0)
    // Plain fa options would give the Jalali date ۱۴۰۵/۹/۱۰.
    expect(new Intl.DateTimeFormat('fa', formats.fa?.short).format(date)).toBe('2026/12/1, 12:00')
  })

  // A locale without an entry does not fail loudly: vue-i18n walks the
  // fallback chain, finds the `en` format and formats with the `en` locale,
  // so the user gets US-style dates (and `fallbackWarn: false` hides it).
  it('registers the short format for every configured locale', () => {
    expect(configuredLocales.length).toBeGreaterThan(10)
    expect(Object.keys(formats).sort()).toEqual([...configuredLocales].sort())
  })

  it('formats hi short dates in the Hindi locale, not the en fallback', () => {
    const i18n = createI18n({
      legacy: false,
      locale: 'hi',
      fallbackLocale: config.fallbackLocale,
      missingWarn: false,
      fallbackWarn: false,
      datetimeFormats: config.datetimeFormats
    })
    const date = new Date(2026, 11, 1, 15, 0)
    const expected = new Intl.DateTimeFormat('hi', { dateStyle: 'short', timeStyle: 'short' }).format(date)
    expect(expected).not.toBe(new Intl.DateTimeFormat('en', { dateStyle: 'short', timeStyle: 'short' }).format(date))
    expect(i18n.global.d(date, 'short')).toBe(expected)
  })
})
