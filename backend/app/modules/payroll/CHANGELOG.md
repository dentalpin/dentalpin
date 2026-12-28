# Changelog - payroll module

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- feat(i18n): Persian (`fa`) locale for the module's frontend layer.

### Fixed

- fix(#1460): the period detail page pages through the period's entries (50 per page, pager over `total`) and steps back a page when the last entry of the last page is deleted; entries past the first 50 were never shown.
- fix(#1485): emptying the base amount in the profile edit form clears it. The form left the key out of the PATCH body, so the stored amount stayed.
- fix(#1151): `PATCH /profiles/{id}` with `payment_type`, `currency` or `is_active` set to `null`, and `PATCH /entries/{id}` with `gross` or `deductions` set to `null`, are a 422 instead of a 500 (the entry case was a `TypeError` in the balance check).
- fix(#1138): entry amounts and the profile base amount accept at most two decimals (422 otherwise), so a stored entry always balances; the entry form checks the balance in whole cents like the API.
- fix(#774): a period status change locks the row and re-reads its status before checking the transition. Two requests at once both passed the check on their unlocked copy and published `payroll.period.status_changed` twice; the second now answers 409.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

### Added

- feat(i18n): Hindi (`hi`) locale for the module's frontend layer.
- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- feat(#232): the three sidebar entries group under the Financials header (`nav.section` "financials").
- Draft delete actions (follow-up to #390, now merged): remove-entry
  and delete-empty-period buttons with confirmation on the entries and
  periods pages; 409s render as error toasts.
- Admin-only frontend layer (issue #391): profiles, periods,
  period-detail entries and reports pages under `/payroll/*`, backend-
  driven nav (manifest `frontend.navigation`), `PERMISSIONS.payroll.*`
  mirror, 10 layer locales, user-manual screens en/es. Profile form
  defaults to the clinic currency. Entry/period
  remove actions wait for #399 (draft deletes) to merge.
- Draft corrections (issue #390): `DELETE /entries/{id}` and
  `DELETE /periods/{id}` (204, `payroll.write`) — entries delete while
  their period is draft (409 after close); periods delete while draft
  AND empty (409 otherwise). Closed/paid records stay immutable.
- Initial module (roadmap issue #229, approved v1): staff payroll with
  encrypted bank/tax data, monthly periods, raw entries, reports.
- 3 tables on own Alembic branch (`payr_0001`, no `depends_on`):
  `payroll_profiles` (Fernet-encrypted bank/tax, unique per
  clinic+user), `payroll_periods` (`YYYY-MM`, draft/closed/paid),
  `payroll_entries` (gross/deductions/net stored as entered, unique per
  period+user).
- Plaintext boundary: write-only secrets, masked responses (`last_4` +
  `has_*`), masked event payloads, no agent tools.
- RBAC: `payroll.read/write`, `payroll.reports.read`, admin-only.
  Profiles/entries only accept users with a membership in the clinic.
- Events `payroll.profile.updated`, `payroll.period.status_changed`.
