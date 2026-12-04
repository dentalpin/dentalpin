import { describe, expect, it } from 'vitest'
import { phoneKey, phonesMatch } from '../../app/utils/phoneKey'

describe('phoneKey / phonesMatch (#1373)', () => {
  it('keeps the trailing 9 digits of a digits-only copy', () => {
    expect(phoneKey('+34 612 34 56 78')).toBe('612345678')
    expect(phoneKey('612.34.56.78')).toBe('612345678')
    expect(phoneKey('+1 (212) 555-0007')).toBe('125550007')
  })

  it('compares shorter numbers whole', () => {
    expect(phoneKey('612 345')).toBe('612345')
  })

  it('matches the same number in any format, with or without country prefix', () => {
    expect(phonesMatch('+34 612 34 56 78', '612.34.56.78')).toBe(true)
    expect(phonesMatch('2125550007', '+1 (212) 555-0007')).toBe(true)
    expect(phonesMatch('612345679', '612345678')).toBe(false)
  })

  it('never matches an empty number', () => {
    expect(phonesMatch(null, '612345678')).toBe(false)
    expect(phonesMatch('', '')).toBe(false)
  })
})
