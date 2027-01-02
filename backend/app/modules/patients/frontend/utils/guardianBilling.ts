import type { LegalGuardian, PatientAddress, PatientBillingAddress } from '~~/app/types'

export interface BillingDraft {
  billing_name: string
  billing_tax_id: string
  billing_email: string
  billing_address: PatientBillingAddress
}

export function hasBillingData(draft: Partial<BillingDraft>): boolean {
  return [draft.billing_name, draft.billing_tax_id, draft.billing_email,
    draft.billing_address?.street, draft.billing_address?.city,
    draft.billing_address?.postal_code, draft.billing_address?.province].some(value => !!value?.trim())
    || (!!draft.billing_address?.country?.trim() && draft.billing_address.country.trim() !== 'ES')
}

export function activeGuardian(guardian: (LegalGuardian & { status?: string }) | null | undefined): LegalGuardian | null {
  return guardian && guardian.status !== 'archived' ? guardian : null
}

/** A new draft, never a live link. The caller must confirm replacement first. */
export function billingFromGuardian(
  guardian: (LegalGuardian & { status?: string }) | null | undefined,
  country = 'ES'
): BillingDraft | null {
  if (!activeGuardian(guardian) || !guardian?.dni?.trim()) return null
  return {
    billing_name: guardian.name,
    billing_tax_id: guardian.dni.trim(),
    billing_email: guardian.email?.trim() || '',
    billing_address: { street: guardian.address?.trim() || '', city: '', postal_code: '', province: '', country }
  }
}

export function patientAddressParts(address: PatientAddress | null | undefined): PatientBillingAddress {
  return { city: address?.city || '', postal_code: address?.postal_code || '', province: address?.province || '', country: address?.country || 'ES' }
}
