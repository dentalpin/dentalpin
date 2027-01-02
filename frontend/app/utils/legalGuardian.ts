import type { LegalGuardian } from '~~/app/types'

export function classifyGuardianQuery(raw: string) {
  const value = raw.trim().replace(/\s+/g, ' ')
  const compact = value.replace(/[\s.-]/g, '')
  if (compact.includes('@')) return { field: 'email', value } as const
  if (/^(?:\d{8}|[XYZ]\d{7})[a-z]$/i.test(compact)) return { field: 'dni', value } as const
  if (/^(?:\d{8}|\d{7}[a-z])$/i.test(compact)) return { field: 'dni', value, incomplete: true } as const
  if (/^(?:[6789]\d{8}|(?:\+|00)\d{8,15})$/.test(compact)) return { field: 'phone', value } as const
  if (/\p{L}/u.test(compact)) return { field: 'name', value } as const
  return { field: null, value } as const
}

const limits = { name: 100, relationship: 50, dni: 20, phone: 20, address: 200 }
export type GuardianField = keyof LegalGuardian
export type GuardianErrors = Partial<Record<GuardianField, string>>

export function validateGuardian(guardian: LegalGuardian): GuardianErrors {
  const errors: GuardianErrors = {}
  for (const [field, limit] of Object.entries(limits) as [keyof typeof limits, number][]) {
    const value = guardian[field] ?? ''
    if (Array.from(value).length > limit) errors[field] = field + 'Length'
  }
  if (!guardian.name.trim()) errors.name = 'nameRequired'
  if (!guardian.phone.trim()) errors.phone = 'phoneRequired'
  const email = guardian.email?.trim()
  if (email && !/^[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+$/.test(email)) errors.email = 'email'
  return errors
}

export function isEmptyGuardian(guardian: LegalGuardian) {
  return guardian.relationship === 'parent'
    && ![guardian.name, guardian.dni, guardian.phone, guardian.email, guardian.address, guardian.notes]
      .some(value => value?.trim())
}

export function guardianServerErrors(detail: unknown) {
  const fields: GuardianErrors = {}
  let general = !Array.isArray(detail) || !detail.length
  if (Array.isArray(detail)) {
    for (const issue of detail) {
      const field = Array.isArray(issue?.loc) && issue.loc[0] === 'body' ? issue.loc[1] : undefined
      if (typeof field === 'string' && (Object.hasOwn(limits, field) || field === 'email' || field === 'notes')) {
        fields[field as GuardianField] = field
      } else {
        general = true
      }
    }
  }
  return { fields, general }
}
