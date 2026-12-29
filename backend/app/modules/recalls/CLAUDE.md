# Recalls module

Patient contact workflow (UI: Patients to contact / Pacientes por contactar). Receptionists mark a patient to be called
in month *X*, work a monthly contact queue, log attempts, auto-link
booked appointments. Foundation for a future outreach module that
will subscribe to `recall.*` events with WhatsApp/SMS/email
automation. Recalls itself never sends.

Issue #62. Spec: `docs/features/recalls.md`.

## Public API

Routes mounted at `/api/v1/recalls/`.

| Method | Path                              | Permission        |
|--------|-----------------------------------|-------------------|
| GET    | `/`                               | `recalls.read`    |
| POST   | `/`                               | `recalls.write`   |
| GET    | `/stats/dashboard`                | `recalls.read`    |
| GET    | `/suggestions/next`               | `recalls.read`    |
| GET    | `/settings`                       | `recalls.read`    |
| PUT    | `/settings`                       | `recalls.write`   |
| GET    | `/export.csv`                     | `recalls.read`    |
| GET    | `/patients/{patient_id}`          | `recalls.read`    |
| GET    | `/{id}`                           | `recalls.read`    |
| PATCH  | `/{id}`                           | `recalls.write`   |
| POST   | `/{id}/snooze`                    | `recalls.write`   |
| POST   | `/{id}/cancel`                    | `recalls.write`   |
| POST   | `/{id}/done`                      | `recalls.write`   |
| POST   | `/{id}/attempts`                  | `recalls.write`   |
| GET    | `/{id}/attempts`                  | `recalls.read`    |
| POST   | `/{id}/link-appointment`          | `recalls.write`   |
| DELETE | `/{id}`                           | `recalls.delete`  |

## Dependencies

`manifest.depends = ["patients", "agenda"]`.

Treatment-plan integration is **event-driven only** — recalls reads
the `treatment_category_key` snapshot field that treatment_plan added
to its `treatment_plan.treatment_completed` payload. Recalls does
NOT depend on treatment_plan or catalog: no imports, no FKs.

## Permissions

`recalls.read`, `recalls.write`, `recalls.delete`. Default role
mapping grants read+write to admin, dentist, hygienist, assistant,
receptionist; only admin gets delete.

## Tools exposed

Agent tools in `tools.py` (wrap `RecallService`, no logic duplicated).

| Tool | Category | Wraps | Permission |
|---|---|---|---|
| `list_due_recalls` | READ | `RecallService.list` | `recalls.read` |
| `get_recall` | READ (`exposes_free_text`) | `RecallService.get_with_attempts` | `recalls.read` |
| `create_recall` | WRITE | `RecallService.create` | `recalls.write` |
| `log_contact_attempt` | WRITE | `RecallService.log_attempt` | `recalls.write` |
| `snooze_recall` | WRITE | `RecallService.snooze` | `recalls.write` |
| `complete_recall` | WRITE | `RecallService.mark_done` | `recalls.write` |

`list_due_recalls` accepts `to_call` as the call queue status and keeps the service defaults (archived + do_not_contact
excluded) and omits `reason_note`, so it stays cloud-eligible under
redaction. `get_recall` returns the free-text notes and attempt log —
flagged `exposes_free_text=True`, the bridge drops it from the tool list
when redaction is on. `list_due_recalls` takes a `page` (`limit` stays the
page size, max 50) and answers `total`, `page` and `has_more` (#1768).

## Events emitted

| Event              | When                                                 |
|--------------------|------------------------------------------------------|
| `recall.created`   | new recall row inserted (duplicate-guard fires = no event) |
| `recall.due`       | reserved for future cron — not published in V1       |
| `recall.completed` | recall transitions to `done`                         |
| `recall.snoozed`   | recall snoozed N months                              |
| `recall.cancelled` | recall cancelled (manual or via `patient.archived`)  |

## Events consumed

| Event                                | Handler                          | Effect |
|--------------------------------------|----------------------------------|--------|
| `appointment.scheduled`              | `on_appointment_scheduled`       | Link the selected recall or auto-link a single eligible unlinked recall, including `contacted_scheduled`. |
| `appointment.completed`              | `on_appointment_completed`       | Mark linked recall as `done`, also one the patient archive parked in `needs_review`. |
| `appointment.cancelled`              | `on_appointment_cancelled`       | Unlink, revert `contacted_scheduled` → `pending`. |
| `appointment.no_show`                | `on_appointment_no_show`         | Same as a cancellation: unlink, revert `contacted_scheduled` → `pending`, so the patient is called again and the next visit can link and close the recall (#1308). |
| `treatment_plan.treatment_completed` | `on_treatment_plan_completed`    | Logging-only stub. Suggestion is pulled by the frontend via `GET /suggestions/next`; keeps state stateless and avoids stale dismissals. |
| `patient.archived`                   | `on_patient_archived`            | Active recalls (`pending`/`contacted_no_answer`/`contacted_scheduled`) → `needs_review`; the old status goes to `status_before_archive`. |
| `patient.restored`                   | `on_patient_restored`            | Recalls still in `needs_review` with `status_before_archive` get that status back (`contacted_scheduled` whose appointment was released meanwhile → `pending`); the marker is cleared on every recall of the patient (#1573). |
| `gdpr.erasure.executed` | `erasure.RecallsErasureContributor` (contributor, not a subscribed handler) | Clears the patient's contact-attempt notes whose channel matches an erased contact category; the recall and its clinical `reason_note` stay (#546, ADR 0038). |

## Frontend integration (slot registrations)

Registered in `frontend/plugins/slots.client.ts`:

- `patient.summary.actions` — "Set recall" button on patient hero.
- `patient.summary.feed` — recall pill + recent history.
- `odontogram.condition.actions` — per-treatment "Set recall". Needs
  `treatmentId` + `patientId` in the ctx (both hosts — odontogram
  `ConditionsList`, treatment_plan `PlanTreatmentList` — send them);
  renders nothing without `patientId`. Never fetch the treatment from
  the odontogram API here: that route needs `odontogram.treatments.read`,
  which the hygienist/assistant/receptionist lack (#1272).
- `appointment.completed.followup` — close-out prompt (modal body).
- `dashboard.attention` — due / overdue / conversion widget.
- `settings.sections` — reason intervals + category map editor.

The `/recalls` page (`pages/recalls/index.vue`) is the receptionist's
monthly call list. `status=to_call` selects pending, unanswered and overdue unlinked scheduled recalls. Overdue ignores the month filter. The list reads the last attempt via a lateral join.
`RecallRow` loads a recall's attempt log from `GET /{id}/attempts` only
when the row is expanded, and re-reads it after logging (#1427). Attempt
responses carry `attempted_by_name` (resolved server-side from `users`):
the call-list roles can't read `/auth/users`, which needs
`admin.users.read`.

## Lifecycle

- `installable=True`, `auto_install=True`, `removable=True`.
- `uninstall()` (default no-op) + Alembic downgrade drop the three
  tables. Round-trip uninstall test enforces this.
- No backup-on-uninstall data dump in V1 — recall history is lost
  on uninstall (documented in admin UI).

## Gotchas

- **No FKs to treatment_plan or catalog.** `linked_treatment_id`
  is a nullable UUID without FK; `linked_treatment_category_key` is
  a string snapshot. Required to keep the dependency contract.
- **Multi-tenancy.** Every query filters by `clinic_id`. The
  `RecallFilters` dataclass + `RecallService.list` always join
  `Patient` to apply the do-not-contact + archived exclusion.
- **Duplicate guard.** Creating a recall for `(patient, reason)`
  that already has an `active` row updates the existing row instead
  of inserting. The endpoint returns 201 either way; `recall.created`
  is published only when a new row was actually inserted.
  `PATCH` keeps the same rule: changing `reason` to one the patient
  already has an active recall for answers 409 naming that recall's
  id, and changes nothing (#1453).
- **Snooze unlinks, closed is final** (#1010). Snoozing clears
  `linked_appointment_id`, so the old visit can't close the recall; `PATCH`
  on a done / cancelled recall is a 409 like every other write.
- **Exact due day follows the month** (#1430). Snooze and a `PATCH` that
  changes `due_month` move an existing `due_date` to the same day in the
  target month, clamped to its last day. An explicit `due_date` in `PATCH`
  takes precedence, including `null` to clear it.
- **Patient exclusions.** Active call list excludes
  `Patient.status="archived"` AND `Patient.do_not_contact=True`.
  Affected recalls go to the `needs_review` bucket (separate filter,
  not deleted). `create()` refuses an archived patient like a foreign
  one (`ValueError` → 404, as the agenda does for appointments; the
  copilot tool gets the same error): `recall.created` would queue a
  reminder to them (#1526). The migration importer inserts `Recall`
  rows directly, so historic recalls of archived patients still import.
- **Restore reverses only the archive cascade** (#1573).
  `status_before_archive` is the marker: set by `on_patient_archived`,
  read and cleared by `on_patient_restored`. A recall already in
  `needs_review` before the archive (leads routing for a do-not-contact
  patient, demo seed) has no marker and stays there. `rec_0002`
  backfills it only for archived, contactable patients, with an inferred
  status; recalls an earlier restore left in `needs_review` are not
  touched (indistinguishable from hand-set ones).
- **Dashboard:** the clinic week uses exact `due_date` only, Monday through Sunday in the clinic timezone. `_conditions` is shared by list, CSV and all four contact counters. `due_from`/`due_to` ignore `month`; `due_next_month` is additive. `exclude_closed` defaults false and only affects an unspecified status. Patient-history links explicitly open all months/statuses with `closed=1`. Conversion uses the chosen target month, defaults to the current clinic month and returns null for an empty denominator. A completed recall needs a logged attempt or a linked appointment to count.
- **Auto-link is conservative — no-op when ambiguous.** Match policy:
  same patient + due_month ≤ appointment month + status active +
  no existing link. Reason match is not gated on agenda's free-text
  `treatment_type`. When the patient has **two or more** active
  recalls that match, the auto-link bails out and waits for an
  explicit link via the "Agendar cita" row action (which passes
  `recall_id`) or `POST /recalls/{id}/link-appointment`. Explicit selection checks clinic,
  patient, active status and absence of a link.
- **CSV export labels come from the module's UI messages** (#1828).
  `csv_labels.recall_label` reads `frontend/i18n/locales/<lang>.json`
  (`recalls.reasons` / `priority` / `status`) for the `locale` query
  param, falling back to the base language, then English, then the
  code. A new code needs its UI label, or the CSV prints the code. The
  file starts with a UTF-8 BOM for Excel.
- **Reason intervals are 0..60 months.** `PUT /settings` answers 422
  for anything else (the panel's `min`/`max`); `0` means "no
  suggestion for this reason". `suggest_next_for_treatment` also skips
  a stored value outside that range (rows saved before the bound) and
  returns no suggestion instead of an overdue date or a `date`
  overflow 500 (#1244).

## Related ADRs

- `docs/adr/0001-modular-plugin-architecture.md`
- `docs/adr/0002-per-module-alembic-branches.md`
- `docs/adr/0003-event-bus-over-direct-imports.md`
- `docs/adr/0005-relative-permissions.md`

## CHANGELOG

See `./CHANGELOG.md`.
