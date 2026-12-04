/**
 * Trailing-9-digits phone comparison key — the frontend twin of the
 * backend's `leads/matching.py` `phone_key` and of the patient search's
 * phone mode (`patients/service.py`, #1373). "612 34 56 78",
 * "+34 612-34-56-78" and "612.34.56.78" all give "612345678".
 *
 * Used only for "a patient with this phone already exists" warnings, so a
 * drift here shows a warning that is slightly wrong, never a wrong write.
 */
export function phoneKey(value: string | null | undefined): string {
  const digits = (value ?? '').replace(/\D/g, '')
  return digits.length >= 9 ? digits.slice(-9) : digits
}

export function phonesMatch(a: string | null | undefined, b: string | null | undefined): boolean {
  const key = phoneKey(a)
  return key.length > 0 && key === phoneKey(b)
}
