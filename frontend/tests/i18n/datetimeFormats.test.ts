import { describe, expect, it } from 'vitest'
import i18nConfig from '../../i18n/i18n.config'

// vue-i18n's d(value, 'short') formats with Intl.DateTimeFormat(locale, options),
// so the named format's options decide the calendar and the digits.
const formats = i18nConfig().datetimeFormats as Record<string, { short: Intl.DateTimeFormatOptions }>

describe('datetimeFormats', () => {
  it('formats fa short dates in the Gregorian calendar with Latin digits', () => {
    const date = new Date(2026, 11, 1, 12, 0)
    // Plain fa options would give the Jalali date ۱۴۰۵/۹/۱۰.
    expect(new Intl.DateTimeFormat('fa', formats.fa?.short).format(date)).toBe('2026/12/1, 12:00')
  })
})
