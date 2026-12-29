# Changelog — recalls module

## Unreleased
- feat(#1948): register the "calls to make" counter of the Home Pending card from the module (`registerPendingCounter`, `status=to_call`).

- fix: share card/list/export predicates; exclude undated recalls from the clinic week; add next-month counts and optional closed-item filtering, keyboard-accessible contact cards and full patient history.

- fix: count all contacted recalls, allow explicit booking from declined or review, and expose the call queue filter to the agent.

- fix(#1922, #1923, #1925): return overdue bookings without an appointment to the call queue and its counters. Show all months while filtering overdue calls.
- fix(#1922): the default call queue shows pending and unanswered recalls, including the last attempt date and outcome.
- fix(#1923): overdue calls span all earlier months and the month filter can be cleared.
- fix(#1924): booking links a single eligible recall even after a scheduled attempt. An explicit recall ID selects the row.
- fix(#1925): count exact-date recalls in the clinic week, keep month-only recalls in month views, and calculate conversion by contacted recalls. Show a dash for an empty cohort.
- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#1953): recall events carry `recommended_by`, so the activity journal names who created the recall.
- fix(#1828): `GET /export.csv` starts with a UTF-8 BOM, so Excel shows accented names instead of "JosÃ©", and takes `locale` (the host locales, default `en`): reason, priority and status are written in that language from the module's own UI messages (`csv_labels.py`) instead of the stored codes. The call list sends its UI language.
- fix(#1768): the `list_due_recalls` copilot tool takes `page` and answers `page` and `has_more`; it always read page 1, so recalls past `limit` (max 50) in a month were unreachable.
- fix(#1551): `GET /export.csv` takes the same filters as `GET /` (adds `patient_id`, `include_archived_patients`, `include_do_not_contact`) and the call list sends it the list's own filters, so an export from `/recalls?patient_id=` holds that patient's recalls instead of the whole clinic's; the `professional` column holds the professional's name (from `users`) instead of the UUID.
- fix(#1557): the patient-summary hero card (`SetRecallButton`) and feed (`RecallSummaryFeed`) refetch the patient's recalls each time they mount (`usePatientRecalls().revalidate()`, one request shared by both); `ensureLoaded()` fetched only once per app session, so recalls set from a treatment row, changed on /recalls or by the close-out prompt stayed hidden until a full reload.
- fix(#1573): subscribes to `patient.restored` and gives the recalls the `patient.archived` cascade parked in `needs_review` their previous status back (new nullable `status_before_archive` column, `rec_0002`, with a backfill for archived patients); they stayed in `needs_review` after a restore, off the call list, the dashboard counts and the auto-link. Recalls already in `needs_review`, or closed while the patient was archived, keep their status. `appointment.completed` also closes a linked recall the archive parked.
- fix(#1526): `POST /` and the `create_recall` copilot tool refuse an archived patient (404 "Patient not found in this clinic", as the agenda does for appointments); the recall used to be created off the call list and `recall_reminders` queued a reminder to the patient.
- fix(#1430): snoozing or moving a recall's due month keeps its exact due day in the target month, clamped to month end; an explicit due date on PATCH still takes precedence.
- fix(#1453): `PATCH /{id}` answers 409 naming the existing recall when the new `reason` already has an active recall for the patient; it used to save, leaving two active recalls for one reason on the call list, which also made auto-link bail out and a later create update either row.
- fix(#1456): the call list pages through all recalls of the month (`UPagination` over `total`, 50 per page) and shows "Showing X–Y of N"; filter and month changes go back to page 1, and a row action quietly re-reads the current page and the counters.
- fix(#1427): the call-list row expands to list its contact attempts from `GET /{id}/attempts` (date, who, channel, outcome, note) and re-reads them after a new attempt; attempt responses carry `attempted_by_name` resolved from `users`, since `/auth/users` needs `admin.users.read`.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1308): a no-show now unlinks the appointment and sends a `contacted_scheduled` recall back to `pending`, like a cancellation; before, the recall stayed scheduled and linked for ever, so the next visit could neither link nor close it.
- fix(#1272): the per-treatment "Set recall" bell opens the modal from the slot ctx (`patientId`) instead of reading `GET /odontogram/treatments/{id}`, which answered 403 for hygienist, assistant and receptionist.
- fix(#1244): `PUT /settings` answers 422 for a reason interval that is not a whole number of months in 0..60 (the panel's range; 0 = no suggestion). `GET /suggestions/next` skips a stored out-of-range interval instead of suggesting an already-overdue month or failing with a 500 on `date` overflow.
- fix(#1176): the month picker, the "next recall" button, the patient summary feed and the set-recall modal read `due_month` as local midnight (`parseDateOnly`), so west of UTC a recall due in March no longer shows as February.
- fix(#1148): a snooze note is stamped with the clinic's day and the author's name instead of the server's UTC day and the user's UUID.

- fix(#1010): snoozing unlinks the appointment, whose completion used to close the snoozed recall, and `PATCH` on a closed recall is a 409.
- fix(#1004): "Due this week" counts recalls whose `due_date` falls in the clinic's Monday-to-Sunday week; it used to count the whole current month, plus next month near month end. Month-only recalls count under the month only.

- fix(#940): `appointment.scheduled` auto-link compares the appointment's month on the clinic's calendar. It used the UTC date, so at a month boundary an evening appointment in a UTC-6 clinic linked next month's recall, and a morning one in a UTC+9 clinic missed this month's.

- fix(#852): a linked appointment must belong to the clinic and to the recall's patient (`link-appointment`, contact attempts, `log_contact_attempt` tool), and an assigned professional must be a professional of the clinic (create, update, `create_recall` tool). Unknown ids were a 500; another patient's appointment was stored, and completing that visit closed this patient's recall. Both now answer 400.

- fix(#804): a done or cancelled recall can no longer be changed. Logging an attempt used to put it back on the active call list, and a closed recall could be cancelled, completed or snoozed again. These actions now lock the row and answer 409, the agent tools return `recall_closed`, and `RecallRow` hides the actions on closed rows.

- fix(#684): the dashboard's `completed_this_month` and `conversion_rate` changed with the app container's `TZ`. The month bounds were naive datetimes compared with `timestamptz` columns, so they were read in the process's zone: the same rows gave 1 on a UTC host and 3 on a Madrid one. They are now midnight in the clinic's `timezone` (`clinic_zone_for`, `app/core/utils/dates.py`), the same zone `today` already came from, so a recall completed at 00:30 on 1 June in a Madrid clinic counts in June on every host.

- fix: the next-recall suggestion now scopes its patient lookup by clinic, so another clinic's patient row is never read. Defence in depth; the row was already discarded before use.
- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix: date-only fields (`YYYY-MM-DD`) are parsed as local midnight
  (`parseDateOnly`, host `utils/wallClock.ts`) instead of `new Date(s)`, which
  is UTC midnight and rendered every such date one day early in zones behind
  UTC — all of the Americas.
- fix(#718): the `overdue` filter, the suggested due month and the dashboard
  month/week windows use the clinic's calendar date instead of the server's.
- docs(#711): the events doc said the module publishes nothing; it
  publishes `recall.created` (read by activity_journal and
  recall_reminders), `snoozed`, `cancelled` and `completed`.

- feat(#546, ADR 0038): expose a `RecallsErasureContributor` instead of
  subscribing to `gdpr.erasure.executed`; `gdpr` pulls it inside the
  erasure transaction. Same per-channel note clearing (recall and
  `reason_note` stay) and the contributor reports its own coverage row.
  Transactional.
- feat(i18n): Hindi (`hi`) locale for the module's frontend layer; Hindi demo seed contact attempts.
- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- fix(#611): the recall CSV export no longer emits live spreadsheet
  formulas. Patient names arrive through the public lead intake and
  `reason_note` is free text; both are now apostrophe-prefixed when they
  start with a formula character. As a side effect, `+34…` phone numbers
  stop being formula cells in Excel.

- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- feat(i18n): Telugu (`te`) demo recall notes in the seed.
- feat(#232): sidebar entry grouped under the Clinical header (`nav.section` "clinical").
- fix(#126): de/it/pl locale parity with en (confirms.cancel / confirms.done).

- feat(i18n): Arabic (ar) locale for the module's frontend layer.
- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).


- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- fix(#101): cancel and mark-done confirm before closing a recall (no undo endpoint exists); cancel gets destructive styling.


- feat(#131): German (de) locale for the module's frontend layer.
- feat(#144, #132): Polish (pl) and Italian (it) locales for the module's frontend layer.
- feat(#334): Hungarian (hu) locale for the module's frontend layer.
- fix(#184): type-check clean — the new-category reason ref is typed to the `reasons` union.
- fix(#183): the four event handlers are transactional (ADR 0019). `on_appointment_scheduled` writes `linked_appointment_id`, an FK to the appointment the publisher has only flushed — from its own session that write was rejected and swallowed, so **auto-link never worked** through the API.
- i18n: add Tamil locale (`ta.json`) with full UI coverage.

- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- fix(ui): surface the API error instead of a generic toast in the recall row (no-answer, snooze), the settings panel and the attempt form.
  `catch {}` discarded the server's message, so any failure read as
  "Error" with no way to tell what went wrong. Now via
  `errorMessage()` / `errorDetail()`.

- i18n: add Portuguese locale (`pt.json`) with full UI coverage.

- i18n: correct French wording in seed note (Contrôle mensuel).

- i18n: add French translations to seed data; fix `t()` dict pattern.

- fix(security): reject `create` when `patient_id` belongs to another
  clinic (audit multi-tenancy #1, #95). Previously the recall was
  inserted with the caller's `clinic_id` but no check that the patient
  was theirs, and the list/export join had no `Patient.clinic_id`
  predicate — so a caller could point a recall at a foreign patient and
  read that patient's name/phone back. `create` now 404s on a foreign
  patient (HTTP and copilot tool paths), and the list join is scoped to
  `Patient.clinic_id` as defense in depth.

- feat(agents): expose `tools.py` for the copilot agentic layer —
  `list_due_recalls`, `get_recall` (READ; the latter `exposes_free_text`),
  `create_recall`, `log_contact_attempt`, `snooze_recall`,
  `complete_recall` (WRITE). Thin wrappers over `RecallService`;
  clinic-scoped; RBAC via existing `recalls.read`/`recalls.write`.

- refactor(perms): migrate the hardcoded ``can('recalls.read')`` route guard on ``/recalls`` to ``PERMISSIONS.recalls.read`` (new entry in the host permissions config; also covers ``recalls.write`` / ``recalls.delete``).
- perf(list): rewrite ``RecallService.list`` to count via a direct
  ``COUNT(Recall.id)`` over the joined ``recalls × patients`` filter
  set instead of materialising the data query as a subquery. Pairs
  with the new ``patients`` indices on ``status`` /
  ``do_not_contact`` to keep the monthly call-list page sub-second.
- docs(user-manual): reescribir pantallas con guía operativa (ES + EN).
- Initial release. Patient call-back workflow (issue #62).
- Tables: `recalls`, `recall_contact_attempts`, `recall_settings`
  on the `recalls` Alembic branch (`rec_0001`).
- Endpoints under `/api/v1/recalls/*` — list, create (duplicate
  guard), detail, snooze, cancel, mark-done, log-attempt, link
  appointment, settings, dashboard stats, suggestions/next, CSV
  export.
- Events published: `recall.created`, `recall.completed`,
  `recall.snoozed`, `recall.cancelled`. `recall.due` enum value
  reserved for a future cron — not published in V1.
- Events consumed: `appointment.scheduled` (auto-link),
  `appointment.completed` (auto-close), `appointment.cancelled`
  (revert), `treatment_plan.treatment_completed` (suggestion hook,
  stateless), `patient.archived` (move active → needs_review).
- Frontend layer registers slot entries in:
  - `patient.summary.actions` — "Set recall" button
  - `patient.summary.feed` — recall pill + recent history
  - `odontogram.condition.actions` — per-treatment "Set recall"
  - `appointment.completed.followup` — "Schedule recall?" prompt
  - `dashboard.attention` — due/overdue/conversion widget
  - `settings.sections` — reason-interval + category-map editor
- Permissions: `recalls.{read,write,delete}`. Receptionist + dentist
  + hygienist + assistant get read+write; admin gets `*`.
- Auto-link policy on `appointment.scheduled` is **conservative**:
  fires only when the patient has exactly one matching active recall.
  Two-plus candidates → no-op, reception links manually from the
  call-list row. Avoids silent wrong-association across multiple
  reasons (no reliable signal in agenda's free-text `treatment_type`).
- `installable=True`, `auto_install=True`, `removable=True`.
  Round-trip uninstall test verifies all three tables drop cleanly.
- Sidebar entry registered via `manifest.frontend.navigation`
  (`/recalls`, icon `i-lucide-bell`, gated by `recalls.read`,
  `order: 25` — between `Agenda` and `Planes de tratamiento`).
  Host i18n adds `nav.recalls` for ES/EN.
