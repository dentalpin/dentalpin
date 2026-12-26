# Changelog — staff_attendance

## Unreleased

- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#1503): `GET /events?day=` without a `limit` returns every punch of that day (was capped at the 100 newest, so the page feed lost the morning clock-ins on busy days); undated lists keep the 100 default.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1102): the `staff_attendance.clocked` payload names the punched member `member_id` (was `user_id`), so activity_journal attributes a punch an admin records for someone else to the admin (`created_by`).

- fix(#953): punches are serialized per member (transaction-scoped advisory lock). A double tap passed the alternation check twice and stored two consecutive punches of the same kind.

- feat(i18n): Hindi (`hi`) locale for the module's frontend layer.

- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- Follow-up: `AttendanceService.clock()` requires `created_by` (keyword-only)
  and the `clocked` payload no longer carries a null branch (review nit on #501).
- Follow-up: fold `satt_0002_created_by` back into `satt_0001`
  (`created_by` NOT NULL from the start — single-release module);
  dev DBs that applied `satt_0002` must re-stamp the branch.
- Follow-up: nav self-places under `practice`; screen docs mention
  the feed punch times; the attendance page imports the shared core
  `clinicToday()` instead of its own copy (review cross-ref).
- Maintainer round 3: reject future-dated punches (422 past now + 5 min
  skew), cross-day open shifts appear on later days (pre-window
  unclosed `in` seeds the report), `punch()` reads the API `message`
  envelope via `errorDetail()`; day feed shows punch times; events.md +
  CLAUDE.md document the `staff_attendance.clocked` payload.
- Round 2: pairs clip to the window on both ends (multi-day sums are
  exact), `open` means no closing punch exists at all (forward query),
  half-open day windows, single toast on 409 (`errorToast: false`).

- Clinic-local day windows (`Clinic.timezone`, naive input = wall clock),
  positional duplicate guard (neighbours, not tail), overnight-shift
  carry-over with day-boundary cap, `created_by` on every punch
  (NOT NULL column, folded into `satt_0001`), `staff_attendance.clocked` event.

- Initial module: clock in/out events (`POST /events`, 409 on
  consecutive same-kind punches), current state (`GET /status/{id}`),
  daily pairing report (`GET /report`, open shifts flagged).
- Clinic-scoped member picker (`GET /members`) — staff list reads the
  module endpoint, not the admin-only `/auth/users` surface.
- Attendance page (`/attendance` nav, order 93) with clock form,
  today feed, and report table; 10 layer locales.
- HTTP coverage for denied roles (403) and cross-clinic isolation.
- Later (own design): shifts, overtime, payroll linkage (see CLAUDE.md).
