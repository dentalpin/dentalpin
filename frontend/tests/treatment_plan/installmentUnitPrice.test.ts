import { describe, expect, it } from 'vitest'
import {
  installmentUnitPriceOverride,
  parseInstallmentUnitPrice
} from '~/utils/planInstallments'

describe('parseInstallmentUnitPrice', () => {
  it('treats an empty field as "use the catalog price"', () => {
    expect(parseInstallmentUnitPrice('')).toEqual({ valid: true, value: null, errorKey: null })
    expect(parseInstallmentUnitPrice('  ')).toEqual({ valid: true, value: null, errorKey: null })
    expect(parseInstallmentUnitPrice(null).valid).toBe(true)
  })

  it('accepts comma and dot decimals and normalises to two decimals', () => {
    expect(parseInstallmentUnitPrice('80').value).toBe('80.00')
    expect(parseInstallmentUnitPrice('80,5').value).toBe('80.50')
    expect(parseInstallmentUnitPrice('80.25').value).toBe('80.25')
    expect(parseInstallmentUnitPrice(80).value).toBe('80.00')
  })

  it.each(['0', '-5', 'abc', '80.123', '1,2,3', '1e3'])('rejects %s', (raw) => {
    expect(parseInstallmentUnitPrice(raw)).toEqual({
      valid: false,
      value: null,
      errorKey: 'invalidAmount'
    })
  })
})

describe('installmentUnitPriceOverride', () => {
  it('sends nothing when the user may not change prices', () => {
    expect(installmentUnitPriceOverride('80', '85.00', false)).toBeNull()
  })

  it('sends nothing when the price equals the catalog price', () => {
    expect(installmentUnitPriceOverride('85', '85.00', true)).toBeNull()
    expect(installmentUnitPriceOverride('85,00', 85, true)).toBeNull()
  })

  it('sends nothing for an empty or invalid field', () => {
    expect(installmentUnitPriceOverride('', '85.00', true)).toBeNull()
    expect(installmentUnitPriceOverride('abc', '85.00', true)).toBeNull()
  })

  it('sends the typed price when it differs from the catalog one', () => {
    expect(installmentUnitPriceOverride('80', '85.00', true)).toBe('80.00')
    expect(installmentUnitPriceOverride('80', null, true)).toBe('80.00')
  })
})
