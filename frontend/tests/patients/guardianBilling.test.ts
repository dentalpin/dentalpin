import { describe, expect, it } from 'vitest'
import { billingFromGuardian, hasBillingData, patientAddressParts } from '../../../backend/app/modules/patients/frontend/utils/guardianBilling'

const guardian = { name: 'Lucía Ejemplo Prueba', relationship: 'parent', phone: '000000000', dni: '00000000T', email: 'lucia@ejemplo.invalid', address: 'Calle Demo 12' }

describe('guardian billing copy', () => {
  it('copies a complete guardian to a new draft', () => {
    expect(billingFromGuardian(guardian)).toEqual({ billing_name: guardian.name, billing_tax_id: guardian.dni, billing_email: guardian.email, billing_address: { street: guardian.address, city: '', postal_code: '', province: '', country: 'ES' } })
  })
  it('requires a nonblank DNI and an active guardian', () => {
    expect(billingFromGuardian({ ...guardian, dni: '  ' })).toBeNull()
    expect(billingFromGuardian(undefined)).toBeNull()
    expect(billingFromGuardian({ ...guardian, status: 'archived' })).toBeNull()
  })
  it('leaves address and email empty when absent', () => {
    const result = billingFromGuardian({ ...guardian, address: '', email: '' })!
    expect(result.billing_address.street).toBe('')
    expect(result.billing_email).toBe('')
  })
  it('detects existing data without treating the default country as data', () => {
    expect(hasBillingData({ billing_address: { country: 'ES' } })).toBe(false)
    expect(hasBillingData({ billing_address: { city: 'Granada' } })).toBe(true)
    expect(hasBillingData({ billing_email: 'old@ejemplo.invalid' })).toBe(true)
  })
  it('copies only structured patient address parts', () => {
    expect(patientAddressParts({ street: 'Other', city: 'Granada', postal_code: '18000', province: 'Granada', country: 'ES' })).toEqual({ city: 'Granada', postal_code: '18000', province: 'Granada', country: 'ES' })
  })
})
