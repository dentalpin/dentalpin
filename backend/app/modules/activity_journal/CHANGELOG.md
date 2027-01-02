# Changelog — activity_journal module

## Unreleased

- feat(#1993): records `agenda.day_sheet_printed` (who printed which daily sheet).
- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#1953): `sent_by` (`budget.sent`, `invoice.sent`) and `rejected_by` (`budget.rejected`) are actor keys, and the publishers of `appointment.scheduled`, `patient.created/archived`, `budget.sent/rejected`, `invoice.sent`, `treatment_plan.treatment_added/removed/budget_sync_requested` and `recall.created` now send the acting user, so those rows name the staff member.
- feat(#1606): the actor of `odontogram.treatment.performed` is `recorded_by` (who logged it) when present, before `performed_by` (who did the work).

- feat(#1595): Record unsigned consent deletions with the acting user, document and time.

- fix(#1409): `generated_by` is an actor key (`document.generated`), so a generated document is attributed to whoever generated it, not to its author; a public consent signature is unattributed.
- fix(#1412): the journal page's event-type filter is served by `GET /activity_journal/event-types` from the subscription list, so it offers every recorded type. The hand-kept frontend copy lacked `document.generated`, `prescription.issued`/`cancelled`, `staff_attendance.clocked` and `treasury.transferred`/`corrected`.
- fix(#1420): a quote the patient accepted on the public link is unattributed instead of credited to the staff member who created it (the publisher now sends `accepted_by: null`).

- fix(#920): the date filter selects entries by the clinic's calendar day. It used UTC midnights, so an evening action in a UTC-6 clinic was missing from that day's log.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- feat(i18n): Hindi (`hi`) locale for the module's frontend layer.

- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- Subscribe to `prescription.issued` / `prescription.cancelled` (the
  prescriptions module publishes both transactionally with `db=db`),
  so issue/cancel lifecycle lands in the journal.

- feat(#232): sidebar entry grouped under the Practice header (`nav.section` "practice").
- Subscribe to `document.generated` (the documents module publishes it
  transactionally with `db=db`), so generated PDFs land in the journal
  with the acting user (`created_by`) when known.

- feat(i18n): Arabic (ar) locale for the module's frontend layer.


## 0.1.0 — initial release

- Append-only journal of transactionally-published events (25 event
  types across agenda, budgets, billing/payments, patients, recalls,
  odontogram treatments, lab orders and treatment plans), with rows
  written inside publishers' transactions (ADR 0019).
- Read-only HTTP surface with event-type/patient/date filters and
  pagination; per-entry payload viewer on the frontend.
- Agent tool `search_activity` (`exposes_free_text=True`).
- Sidebar entry (`nav.journal`) gated on `activity_journal.read`.
- `auto_install=False`, `removable=True`, own Alembic branch
  (`activity_journal`), uninstall round-trip + tenant isolation +
  transactional-handler tests.
- Admin-only role permissions by default; clinics can widen from the
  module admin UI.
- Docs: technical overview/events/permissions pages, user manual en+es.
