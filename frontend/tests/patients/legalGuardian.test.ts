import { describe, expect, it } from 'vitest'
import { classifyGuardianQuery, guardianServerErrors, isEmptyGuardian, validateGuardian } from '~/utils/legalGuardian'

describe('Guardian search', () => {
  it.each([
    ['00000000T', 'dni'], ['12.345.678-z', 'dni'], ['x0000000t', 'dni'], ['Y-0000000-A', 'dni'], ['Z0000000b', 'dni'],
    ['600000000', 'phone'], ['700000000', 'phone'], ['800000000', 'phone'], ['900000000', 'phone'],
    ['+34 600 000 000', 'phone'], ['0034-600.000.000', 'phone'], ['+44 20 0000 0000', 'phone'],
    ['+12345678', 'phone'], ['00123456789012345', 'phone'],
    ['533894444', null], ['1234567', null], ['1234567890', null], ['+1234567', null], ['+1234567890123456', null],
    ['12345678', 'dni', true], ['1234567T', 'dni', true], ['00.000.000', 'dni', true],
    ['Ángela Demo', 'name'], ['Marta 2', 'name'], ['demo@ejemplo.invalid', 'email'], ['', null]
  ] as const)('classifies %s', (query, field, incomplete) => {
    const result = classifyGuardianQuery(query)
    expect(result.field).toBe(field)
    expect('incomplete' in result).toBe(Boolean(incomplete))
  })

  it('keeps punctuation and collapses whitespace', () => {
    expect(classifyGuardianQuery('  +34  600-000.000  ')).toEqual({ field: 'phone', value: '+34 600-000.000' })
  })
})

describe('Guardian validation', () => {
  const valid = { name: 'Marta Demo Ejemplo', phone: '600000000', relationship: 'parent' }

  it.each([['name', 100], ['relationship', 50], ['phone', 20], ['dni', 20], ['address', 200]] as const)(
    'checks the %s limit in code points', (field, limit) => {
      expect(validateGuardian({ ...valid, [field]: '😀'.repeat(limit) })).toEqual({})
      expect(validateGuardian({ ...valid, [field]: 'x'.repeat(limit + 1) })).toEqual({ [field]: field + 'Length' })
    }
  )

  it('flags every invalid field and accepts a blank email', () => {
    expect(validateGuardian({ ...valid, name: ' ', phone: '', email: 'ana@correo' })).toEqual({
      name: 'nameRequired', phone: 'phoneRequired', email: 'email'
    })
    expect(validateGuardian({ ...valid, email: ' ' })).toEqual({})
    expect(validateGuardian({ ...valid, email: 'ana@ejemplo.invalid' })).toEqual({})
  })

  it('distinguishes a blank form from a partial edit', () => {
    const empty = { ...valid, name: '', phone: '' }
    expect(isEmptyGuardian(empty)).toBe(true)
    expect(isEmptyGuardian({ ...empty, notes: 'Demo' })).toBe(false)
    expect(isEmptyGuardian({ ...empty, relationship: 'other' })).toBe(false)
  })

  it('maps known body fields and handles unknown or malformed issues', () => {
    expect(guardianServerErrors([{ loc: ['body', 'phone'] }, { loc: ['body', 'email'] }])).toEqual({
      fields: { phone: 'phone', email: 'email' }, general: false
    })
    expect(guardianServerErrors([{ loc: ['body', 'phone'] }, { loc: ['body', 'unknown'] }])).toEqual({
      fields: { phone: 'phone' }, general: true
    })
    expect(guardianServerErrors(undefined).general).toBe(true)
  })
})
