/**
 * BCP 47 tag to hand to ``Intl`` and ``toLocale*String`` for a UI locale code.
 *
 * The UI locale codes are valid tags, so every language but Persian is
 * returned as is. Plain ``fa`` makes ``Intl`` pick the Persian (Jalali)
 * calendar and Persian digits; DentalPin shows Gregorian dates with Latin
 * digits in every language, so ``fa`` maps to the same calendar and digits
 * through the ``-u-`` extension (#1329).
 */
export function intlLocale(code: string): string {
  return code === 'fa' ? 'fa-u-ca-gregory-nu-latn' : code
}
