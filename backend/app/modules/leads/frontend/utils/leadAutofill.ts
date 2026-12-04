/**
 * Pure helpers behind the convert drawer.
 *
 * Kept out of the component on purpose: they are the one place where the
 * lead -> patient mapping is decided, so they can be unit-tested without
 * mounting a USlideover (see frontend/tests/leads/leadAutofill.test.ts).
 */

export interface LeadNameParts {
  first_name: string
  last_name: string
}

/**
 * Split a single full name at the **first** whitespace.
 *
 * "Marta Ruiz" -> Marta / Ruiz. "Marta" -> Marta / "" (the form requires
 * a last name, so the user completes it). "Marta de la Fuente" ->
 * Marta / de la Fuente. It is a heuristic: the drawer keeps both fields
 * editable and nothing is written until the user confirms.
 */
export function splitFullName(fullName: string | null | undefined): LeadNameParts {
  const trimmed = (fullName ?? '').trim().replace(/\s+/g, ' ')
  if (!trimmed) return { first_name: '', last_name: '' }
  const boundary = trimmed.indexOf(' ')
  if (boundary === -1) return { first_name: trimmed, last_name: '' }
  return {
    first_name: trimmed.slice(0, boundary),
    last_name: trimmed.slice(boundary + 1).trim()
  }
}

// The phone comparison is shared with the patient selector's duplicate
// warning (#1373); re-exported so existing callers keep their import.
export { phoneKey, phonesMatch } from '~~/app/utils/phoneKey'
