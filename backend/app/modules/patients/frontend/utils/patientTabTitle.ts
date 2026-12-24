export interface PatientTabTitleInput {
  first_name?: string | null
  last_name?: string | null
}

/**
 * Format a privacy-safe browser tab title for a patient record:
 * first name as stored + initial of the first surname word, uppercased,
 * followed by a dot (e.g. "María G."). Falls back to the first name alone
 * when there is no surname, or to `fallback` when there is no first name.
 */
export function formatPatientTabTitle(
  patient: PatientTabTitleInput | null | undefined,
  fallback: string
): string {
  const firstName = (patient?.first_name ?? '').trim()
  if (!firstName) return fallback

  const firstSurnameWord = (patient?.last_name ?? '').trim().split(/\s+/)[0] ?? ''
  const initial = Array.from(firstSurnameWord)[0]
  if (!initial) return firstName

  return `${firstName} ${initial.toUpperCase()}.`
}
