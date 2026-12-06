import { describe, expect, it } from 'vitest'
import { SUPPORTED_LOCALES } from '~/constants/languages'
import { intlLocale } from '~/utils/intlLocale'

describe('intlLocale', () => {
  it('returns every shipped UI locale except fa unchanged', () => {
    for (const code of SUPPORTED_LOCALES.filter(code => code !== 'fa')) {
      expect(intlLocale(code)).toBe(code)
    }
  })

  it('maps fa to Gregorian dates with Latin digits', () => {
    const date = new Date(2026, 11, 1, 12, 0)
    // Plain fa: Persian calendar and Persian digits.
    expect(date.toLocaleDateString('fa', { year: 'numeric', month: 'numeric', day: 'numeric' })).toMatch(/[۰-۹]/)
    const formatted = date.toLocaleDateString(intlLocale('fa'), { year: 'numeric', month: 'numeric', day: 'numeric' })
    expect(formatted).toMatch(/^[0-9/\s]+$/)
    expect(formatted).toContain('2026')
  })
})
