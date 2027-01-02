# Changelog — agenda module

## Unreleased

- feat(#1993): printable daily sheet per professional (`GET /agenda/day-sheet`, `/day-sheet.pdf`, `/day-sheet/fields`; page `/appointments/day-sheet`). Optional blocks (appointment notes, last treatment, orthodontic instalment) come from providers registered by their modules (`day_sheet.py`), each gated by its own read permission. The PDF is published as `agenda.day_sheet_printed` and ships labels for all `PDF_LOCALES`. Sheet PDF layout helper lives in `agenda/pdf_sheet.py`. Diagnostic findings (`diagnostico`) are excluded from last-treatment lookups with a fallback label when a treatment has no catalog name; clinical notes and odontogram reads are audited via `record_access`. The scheduled-treatment column is switchable (`treatment=false`, on by default); the sheet header carries only the clinic logo or name (no fiscal data, no page footer) and the room is not printed.
- fix: planned items are validated on every create and update, so an appointment without a patient takes none (400).
- refactor: patient and professional validation lives in `AppointmentService.create_appointment` / `update_appointment` (`PatientNotFoundError`, `InvalidProfessionalError`); the routes and tools map the errors. `allow_inactive_cabinet` is now `historical_import` and covers archived patients and former staff too (migration import only).
- feat(#1990): the date label of the agenda header (week, day, kanban and mobile views) opens a "go to a date" panel — shortcuts for in 2 weeks / 1 / 3 / 6 months (from the clinic's today, month-end safe) and a Monday-first month calendar with a dot on days that already have appointments (reuses `GET /agenda/professional-appointment-days`, honouring the professional filter). Frontend only.
- fix(#1893): Home "today" widgets request the clinic's calendar day as wall-clock bounds instead of the browser's local midnight, so they no longer shift or overlap "To confirm tomorrow" when the device and the clinic are in different time zones.
- fix(#1899): the agenda opens on the clinic's today and fetches the clinic day it draws (naive wall-clock bounds instead of browser-local midnights as UTC), so with the browser in another time zone the day, week, kanban and mobile find-slot views no longer miss part of the day; the Today buttons and the create modal's fallback date use the clinic's today too.
- fix(#1953): `appointment.scheduled` carries `created_by` (the booking user), so the activity journal and the patient timeline name who booked the visit.
- fix(#1924): pass the optional booking context `recall_id` through `appointment.scheduled` when creating an appointment from a call.
- feat(#1834): show clinic-local appointment counts by professional in the Visit days calendar, with separate markers for appointments and marked visits and updated badge contrast.
- feat(#1875): contributes a provider to the global record search (`agenda/search.py`).
- feat: the treatment selector of the appointment modal (create, edit and the picker) shows the amount of the next pending instalment/session of a multi-session treatment with a `Next instalment: 3 of 12` label and the treatment total in small print, instead of the total alone; single-session treatments look as before. Frontend only.
- fix: the staff appointment `.ics` export folds long lines at 75 UTF-8 bytes without splitting a character. (#1797)
- feat: add informative specialist visit-day marks (`agenda_professional_visits`, `GET`/`PUT`/`DELETE /api/v1/agenda/professional-visits`) with a multi-select monthly modal from the agenda toolbar and high-contrast colored badges in week, day, and mobile views. Independent of `schedules`.
- feat: keep the appointment reference when opening a patient file so the performed-treatment confirmation can suggest the clinician from the visit.

- fix(#2048): the professional filter chips in the agenda no longer lose their border — the horizontally scrolling row clipped the chips' 1 px ring on every side; it now has 4 px of inner padding with a matching negative margin, so the layout does not move.
- feat(#1724): share the RFC 5545 writer with a localized, patient-safe appointment calendar and matching Google Calendar URL.
- feat(#1633): show a read-only floating hover card after a 300 ms delay over appointments in the week and day views with patient name, start–end time and duration, professional (with colour), cabinet, phone, treatments/reason, status, and lazy-loaded appointment notes (fetched via `/api/v1/clinical_notes/notes` only when `useAppointmentNotesIndicator` reports notes and the user holds `clinical_notes.notes.read`; cached per appointment until the indicator refetches, e.g. when the visible appointments change or the appointment modal closes, so edited notes are not shown stale). Respects field permissions, hides while dragging/resizing or scrolling, and stays disabled on touch devices.
- feat(#1692): speed up phone booking in the mobile agenda — add a **Find slot** bottom sheet (15/30/45/60 min, 60-day batched lookahead reusing client-side free-slot logic and jumping to/highlighting the next qualifying gap), replace the two-tab + chip row with a compact single-button resource picker bottom sheet (`Professionals` / `Cabinets`), declutter appointment cards (hide professional row when filtered to one professional, show cabinet only when the clinic has >1 cabinet, hide default `scheduled` status chip while showing exceptional statuses as coloured icon + label, 1-line patient + treatment), open a quick-actions bottom sheet on appointment tap (Call, status transitions, Move, Cancel with confirmation, Open — gated by permissions and phone presence; messaging actions come from other modules through the new `appointment.mobile.quick_actions` slot, so agenda never opens WhatsApp without the patient's recorded consent), add a clinic-time red "now" line updated every minute with one-time auto-scroll on today, lighten short gaps (< 30 min) into thin tappable rows, and support horizontal swipe left/right (≥ 60 px) on the timeline to change day.
- fix(#1693): fix the mobile agenda header layout broken by an SSR/CSR hydration mismatch (`useBreakpoint` rendered desktop `AppointmentCalendar` on SSR and hydrated `AppointmentMobileDayView` onto its horizontal toolbar DOM), stack the header rows cleanly (single-line sentence-case date nav + visible **Today** button, full-width 7-day strip with appointment dots and counts in `aria-label`, resource selector and filters), hide the page title on phones while keeping desktop unchanged, and raise mobile header tap targets to ≥ 44 px with AA contrast.
- fix(#1686): the daily view now respects the professional filter (`visibleProfessionals`), hiding columns for deselected professionals, scoping blocked-time availability to visible columns, and mapping horizontal drag-moves across visible columns (clearing all selections still shows every column, matching the weekly view).
- feat(#1632): improve week and day calendar readability — label every 15-minute row in the time gutter (`HH:00` prominent, `:15`/`:30`/`:45` muted with solid/dashed/faint grid lines), highlight hovered empty rows with their exact time, render a clinic-wall-clock "now" line updated every minute, show live `HH:MM–HH:MM` feedback during create/move/resize, add a 4-level `−`/`+` zoom control (`18`/`28`/`40`/`56` px, persisted in `localStorage` under `agenda:zoom` + Ctrl/Cmd + wheel), enforce a 64 px minimum width on overlapping cards with a `+K` popover for collapsed appointments, adapt card content density to available space, and open the daily view when clicking a week day header.
- feat(#1688): set browser tab title for `/appointments` (`Schedule · DentalPin` / `Agenda · DentalPin`).
- fix(#1644): the week and day views widen their hour range to cover the appointments shown, so one booked before opening or after closing gets rows and time labels instead of being drawn above the grid (under the header) or below the last row; blocked-time overlays are shifted onto the widened grid.
- fix(#1561): the home widgets (Unconfirmed for tomorrow, Appointments today, In clinic now, today's timeline) refetch on every mount instead of only while the shared `useHomeAgenda` state is empty; the app has no `<KeepAlive>`, so the `onActivated` refresh never ran and Home showed the session's first load until a reload. Cached rows stay on screen while it loads, and widgets mounting together share one request per range.
- fix(#1577): The last-visit card includes performed treatments and links to the clinical tab when a treatment is most recent.
- Show weekly professional availability in the calendar and mobile day summary, using the optional schedules API.

- fix(#1531): dragging an appointment in the week or day view keeps its real duration (new end = new start + old length) instead of rebuilding the end from its height in 15-minute slots, which turned a 20-minute visit into 15 and a 10-minute one into 15; resize is unchanged.
- feat(#1587): Select scheduled visits for the next opening on Home and confirm or prepare reminders in bulk.
- fix(#1502): `fetchAppointments` (week, day and kanban views) pages through the list endpoint until `total` (500 per page, at most 20 pages) instead of reading one page of 500, so a busy week no longer drops every appointment after the 500th.
- fix(#1445): Allow callers replaying appointments to suppress patient confirmation while preserving the scheduled event.

- fix(#1406): the appointment modal fills an edited appointment's form as soon as it opens instead of after the professionals/notification-settings fetches, so a duration picked during that wait is no longer reset; only create mode waits for them, and a late open never overwrites a newer one.
- refactor(#1329): the appointment modal's "current duration" label formats the minutes through `intlLocale()` instead of `n()`, so Persian shows Latin digits; no change for any other language.

- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1338): the kanban professionals strip reads today's working hours for the clinic's date, not the UTC date; clinics whose date differs from UTC's (New Zealand mornings, California evenings) no longer see every professional as off.
- fix(#1339): the kanban strip shows `on_break` for the gap between two of a professional's shifts; before the first and after the last shift it stays `off`. It never showed a break before.
- fix(#1237): an inactive cabinet no longer takes new appointments (create, move and assign answer 400) and is left out of the appointment picker and agenda resources unless a loaded appointment still sits in it; the kanban board does not accept a drop onto it, and a migration import can still replay history into it.
- fix(#1242): reject an appointment whose end is not after its start on create, update (checked against the stored time when only one is sent) and the copilot book/reschedule tools.
- fix(#1234): picking a different patient in the appointment modal clears the planned treatments chosen for the previous one; they used to stay and the save failed with "does not belong to patient". Reopening the same modal for another appointment keeps that appointment's linked treatments.
- fix(#1217): the public check-in page's `appointments.checkin.confirm`, `confirmHint`, `tooEarly` and `tooLate` strings are translated in ar/hi/ta/te instead of English.
- fix(#1104): the agent tools (`get_appointment`, `get_day_overview`, `book_appointment`, `reschedule_appointment`) return `start_time`/`end_time` in the clinic timezone, like the REST API, so the copilot no longer reports a 10:00 Madrid booking as 09:00.
- fix(#1037): creating from the mobile day view and the kanban header starts on the viewed day, not today.
- fix(#1017): saving an appointment syncs its treatment links instead of re-creating them, so visit notes and completed flags survive; only newly added items must be bookable, so an appointment with a since-completed treatment can be saved.

- Serialize appointment creation, edits and cabinet assignment with a transaction-scoped clinic lock (#905).

- Preserve non-preset appointment durations and omit unchanged start and end times when editing.

- fix: picking treatments in the appointment modal set the duration to 30 min per treatment that had a price, ignoring the catalog's `default_duration_minutes`. It now sums the catalog durations (from the item or its treatment's catalog link).
- fix: moving an unassigned appointment over another unassigned one warned about a "same cabinet" overlap, because `null === null` counted as a match. An appointment with no cabinet now shares no cabinet; the warning about the same professional is unchanged. Found while checking #786.
- fix(#774): `AppointmentService.transition` locks the appointment row and re-reads its status before the state-machine check. Two check-ins (kiosk and reception) or a double-clicked no-show at the same moment both passed the check on their unlocked copy and wrote two status events and two bus events. The second now gets 409 "already in status"; a concurrent second cancel stays a no-op.

- fix(#750): deleting a cabinet whose appointments were all cancelled
  answered 500. The guard only counted non-cancelled appointments, while
  cancelled ones and the cabinet audit trail still reference the row. A
  cabinet with any history now answers 409 and asks to deactivate it.
- fix(#743): removing the last linked plan treatment from an appointment
  in the edit modal did nothing -- the modal dropped `planned_item_ids`
  when the selection was empty, and an omitted key means "keep the
  links". It now sends `[]` when the appointment being edited had links. Backend
  behaviour is unchanged; a test now pins that `[]` clears and an
  omitted key keeps.
- fix(#738): the patient summary's next-appointment card counted elapsed milliseconds (`ceil(diff / 1 day)`), so an appointment later today read "Mañana" and the card never turned green, and it fetched the patient's whole history oldest first, so a long history pushed the next appointment off the page. It now asks for `start_date=now&order=asc` and labels days with `clinicDayOffset` on the clinic wall-clock; the last-visit card and the kanban "next in cabinet" hour read the clinic wall-clock too.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- docs(#707): the router docstring still said cabinets gate on
  `admin.clinic.write` "until Etapa B.2 chunk 3" — they have gated on
  `agenda.cabinets.{read,write}` since that chunk landed. The permissions
  doc gets the five cabinet endpoints, and the one route that gates
  outside this namespace on purpose (`PATCH /appointment-treatments/{id}`
  → `clinical_notes.notes.write`, issue #60) is now written down.
- fix(#701): `AppointmentUpdate.status` is capped at the column length
  (`VARCHAR(20)`); an over-long value was a 500 from the INSERT instead
  of a 422. The status vocabulary itself is still `str` — that is #679.
- fix(#695): the appointment badge in the patient file's **Citas** list
  showed `appointments.checked_in` / `appointments.in_treatment` instead
  of a label. `AppointmentsMode.vue` read the flat `appointments.<status>`
  namespace — a stale duplicate of `appointments.status.*` that never grew
  the two waiting-room statuses — while its own colour helper already
  handled them. It now uses `useAppointmentStatus().statusLabel`, the
  canonical source every other view already shares, and the duplicate is
  gone from the host locales (the cancel toast reads
  `appointments.status.cancelled`, the same string in all 12).

- feat(#480, ADR 0037): `source` claim on check-in tokens. Counter QRs
  (`source=counter`, the staff mint default) auto-submit; mailed reminder
  links (`source=reminder`, minted by the notification sweep with a
  clinic-day TTL) require a press, so mail-scanner pre-fetches can no
  longer check patients in. Missing/unknown sources fail safe to
  `reminder`. Check-in is only accepted inside the start_time window
  (two hours before start until one hour after end; 422 `too_early` /
  `window_closed` with the local start), closing the #464 date-guard
  follow-up. Public check-ins now note `kiosk-checkin`. ar/hi/ta/te
  page strings fall back to English (noted).
- fix(#538): `AGENDA_PUBLIC_SECRET_KEY` is hard-required in production
  (missing, blank, padded, or short values refuse to boot via the shared
  `Settings` validator, alongside `BUDGET_PUBLIC_SECRET_KEY`); the
  dev-only fallback is unchanged.
- feat(i18n): Hindi (`hi`) locale: Hindi default cabinet name (`कक्ष 1`) for clinics created in `hi`.
- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- fix(#590): `validate_professional_access` tolerates duplicated
  membership rows (`.limit(1)` existence read, same fix as #598 for
  orthodontics). `clinic_memberships` has no unique `(clinic_id, user_id)`
  constraint, so a duplicate used to 500 with `MultipleResultsFound`.
- feat(i18n): Telugu (`te`) default cabinet name for new clinics.
- fix(#522): `useCalendarBounds` asked the availability endpoint for the
  previous day's open hours for clinics east of UTC — the calendar hands it
  local midnights and it rendered them with `toISOString()`. Now uses
  `toISODate`.

- Follow-up: QR check-in moved from its own hover button into the
  Quick-actions dropdown (one icon per card again); the dropdown also
  renders when QR is the only action (`hasActions || canCheckin`, so
  transition-less scheduled/confirmed cards keep their QR entry).
- feat: QR check-in - signed 15-minute tokens mint a QR (or link) that
  lets patients check themselves in with no account (`POST
  /appointments/{id}/check-in-token`, `GET .../check-in-qr`,
  unauthenticated rate-limited `POST /public/check-in/{token}`, public
  `/p/check-in/<token>` page with `layout: public`). The mint endpoint
  returns the patient-facing URL built server-side from
  `ALLOWED_ORIGINS`, so the copied link and the QR can never diverge.
  Dedicated `AGENDA_PUBLIC_SECRET_KEY` (falls back to `SECRET_KEY`
  outside production); `note="qr-checkin"` attribution; lean resolve
  in `AppointmentService.public_checkin`; per-IP + per-token limits.
  Consumes through the canonical status machine.

- refactor(#337): `AppointmentTreatment` moved to treatment_plan — agenda no longer declares the model or constructs link rows; booking, eager loading and the visit-note lookup go through the planned-work provider, and the last cross-module FK allowlist entry is drained.

- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).


- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- refactor(#309): booking no longer imports treatment_plan — planned-item eager loading, validation and catalog snapshotting go through the new `PlannedWorkProvider` registry (`planned_work.py`); the import-allowlist entry is drained. The `planned_treatment_item_id` FK stays documented cycle-bound debt.

- feat(#287): the appointment modal's email-only confirmation checkbox and mail dropdown are replaced by channel-aware controls driven by the clinic's manual channels (confirmation/reminder/cancellation per receivable channel).

- fix(#101): a failed appointments fetch renders an error banner with Retry instead of a blank calendar that reads as a free week; the appointment modal's footer cancel now asks for confirmation.

- feat(#207): the appointments page forwards `?plan_id=` to the create modal (`initialPlanId`), which preselects that plan's pending treatments in the treatment selector.

- fix(#108): `validate_planned_items` accepts items from `pending` plans (plan confirmed, quote not yet accepted). It only ever allowed `active`+`draft`, so once the appointment selector started offering `pending` plans the booking failed on save with `Treatment item ... belongs to pending plan`. Terminal plans (`completed`/`closed`) stay rejected, and completion is still gated on `active` — booking ahead of the acceptance is allowed, invoicing against it is not. First test coverage for this gate (`tests/test_appointment_planned_items.py`).

- feat(#129): `GET /agenda/appointments/{id}.ics` — export one appointment as an RFC 5545 iCalendar file (UTC timestamps, CRLF + 75-octet folding, escaped text values, stable `UID` of `<appointment-uuid>@dentalpin.com`, `text/calendar` attachment). Hand-rolled builder in `ics.py`, no new dependency. Registered before the plain `/{id}` route so the `.ics` suffix isn't swallowed by the UUID param.

- fix(#203): the kanban card menu trigger carried `aria-label="Marcar llegada"` in every column; now the neutral `appointments.actionsMenu` ("Acciones de la cita"), added to all five locales.

- feat: `GET /agenda/appointments` accepts `order=asc|desc` (by `start_time`, default `asc`). `LastVisitCard` now fetches the most recent completed visit with a single `order=desc&page_size=1` request instead of paging to the tail (PR #251 follow-up).

- feat(#182): `LastVisitCard` on `patient.summary.cards` (order 21, next to the next-appointment card) — shows the patient's most recent completed appointment (date/time/professional/treatment) with an explicit "Sin visitas previas" empty state, so reception can tell a first-timer from a regular on the Resumen tab. Click opens the appointment on the agenda, or the agenda with the patient pre-selected when there is none.

- fix(#184): type-check clean. `useAppointments`/`useHomeAgenda` expose their lists with `shallowReadonly` (the deep `readonly()` view forced `DeepReadonly<Appointment>` through every child prop); the mobile day summary/timeline called `t()` with a 3-arg (key, fallback, params) form vue-i18n does not have — the keys exist in every locale, so params only; `getCabinetColor` accepts the nullable cabinet; the modal no longer sends a `media` field `PlannedTreatmentItem` does not have.
- fix(#183): appointment events are published with `db=` so recalls, treatment_plan and notifications react inside the request's transaction (ADR 0019).
- feat(onboarding): subscribe to `clinic.created` — create one default cabinet for a new clinic.

- fix(timezones): the mobile day view (free-slot engine, timeline,
  week-strip counts), kanban card labels, home tiles, next-appointment
  card and list view formatted appointment hours with `new Date()`
  — i.e. in the *device's* timezone — while the desktop grid renders
  clinic wall-clock. On a phone in a different zone than the clinic
  the same appointment showed a different hour (12:00 vs 13:00) and
  tapping a free slot booked it at the shifted hour. All hour/day
  rendering now goes through `parseWallClock()` / `clinicNow()`
  (`frontend/app/utils/wallClock.ts`); instant math is unchanged.

- fix(timezones): appointment times entered as naive clinic-local
  wall-clock were persisted unconverted as UTC, so the dashboard
  (which parses instants with `new Date()`) showed them shifted by
  the clinic's UTC offset — e.g. 11:00 → 06:00 in America/Lima
  (issue #161). Naive datetimes (create/update payloads, list
  filters, `get_day_overview` bounds) are now interpreted in
  `clinics.timezone` and stored as UTC; API responses serialize
  `start_time`/`end_time` with the clinic offset so both wall-clock
  consumers (calendar string slicing) and instant consumers agree.
  Kanban day windows are computed in the clinic timezone too. Data
  migration `ag_0006` reinterprets existing rows per clinic.

- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- fix(ui): surface the API error instead of a generic toast in the appointment modal and the kanban board (transition, cabinet assign) plus the unconfirmed panel.
  `catch {}` discarded the server's message, so any failure read as
  "Error" with no way to tell what went wrong. Now via
  `errorMessage()` / `errorDetail()`.

- fix(professionals): the professionals listing (kanban) and
  `validate_professional_access` now check
  `ClinicMembership.is_professional` instead of `role IN (dentist,
  hygienist)`, so an admin who also practises can hold appointments
  (core migration 0006; Telegram report, 2026-07-31).

- feat(agents): two new copilot tools — `reschedule_appointment` (WRITE,
  wraps `AppointmentService.update_appointment`, surfaces `slot_conflict`
  as a structured error) and `update_appointment_status` (WRITE, wraps
  `transition`; invalid transitions return the allowed next states;
  `cancelled` stays exclusive to the DESTRUCTIVE `cancel_appointment`).

- fix(agenda): the appointments page now refetches its active window when
  the shared client data bus signals an `agenda` change (e.g. a copilot
  booking/cancellation), so externally created appointments appear without a
  manual reload. Deduped the post-save/cancel reload into `reloadActiveView`.

- fix(modal): show the correct duration when editing an appointment. The
  `selectedTreatments` watcher recomputed `formData.duration` from a
  treatment-count heuristic and clobbered the value derived from the
  appointment's start/end times during initial edit-mode population. Gated
  the watcher behind `initialDataLoaded` so only user-driven treatment
  changes adjust the duration.
- feat(agents): expose `tools.py` for the copilot agentic layer —
  `get_day_overview` (READ), `book_appointment` (WRITE),
  `cancel_appointment` (DESTRUCTIVE). Thin wrappers over
  `AppointmentService`; clinic-scoped; RBAC via existing
  `agenda.appointments.*`. `find_free_slots` deferred to `schedules`.
  Issue #81 Layer B.
- feat(agents): add `get_appointment` (READ) and `list_cabinets` (READ)
  tools. Issue #81 P0 batch.
- feat(agents): add `list_professionals` (READ) — resolves a
  professional name → id (reuses `kanban_service._fetch_professionals`).
  Staff names returned under `professional_name` (outside the redactor
  PII set) so name resolution works. Issue #81 P1 batch.

- fix(modal): suppress spurious "Se detectaron solapamientos" toast
  after creating an appointment. ``useAppointments.createAppointment``
  mutates the shared ``appointments`` array (same reactive instance the
  parent passes as ``existingAppointments``), so the just-created entry
  briefly self-overlapped with ``formData`` before the modal closed and
  the overlap watcher fired against it. Fix flips
  ``initialDataLoaded`` off at the top of ``handleSave`` — the same
  flag the modal already uses when closing — so the watcher stays quiet
  until the modal reopens.
- fix(modal-tz): "Este slot está fuera del horario" no longer fires
  for in-hours slots when the browser timezone differs from the clinic
  timezone (e.g. Madrid receptionist on an NY clinic). The pre-save
  availability check compared instants — naive form strings interpreted
  as browser-local against ``r.start``/``r.end`` carrying the clinic
  offset — which shifted the slot by the browser↔clinic gap. Now
  compares wall-clock minutes via ``parseIsoParts`` /
  ``isoPartsToDateKey``, mirroring ``useCalendarBounds`` /
  ``useBlockedSegments``.
- feat(notes)!: appointment notes promoted to the polymorphic
  ``clinical_notes`` store. The legacy free-text
  ``appointments.notes`` column is **dropped** (``ag_0005``); the
  ``Notes`` section of ``AppointmentModal`` becomes an
  ``appointment.detail.notes`` slot that ``clinical_notes`` fills with
  ``AppointmentNotesPanel`` (Clínica + Administrativa buttons +
  cronological feed). Patient-facing email templates stop carrying
  the free-text ``notes`` context key (it was internal-only by intent).
  Migration is pre-prod: no data backfill — reset dev with
  ``./scripts/reset-db.sh && ./scripts/seed-demo.sh``.
- feat(ux): `AppointmentModal` header now exposes an "Abrir ficha"
  link next to the selected patient's name. Closes the modal and
  navigates to `/patients/{id}` so receptionists/dentists can jump
  to the clinical record without first cancelling the modal and
  searching the patients list. Gated by `patients.read`; hidden
  when no patient is selected yet.
- fix(calendar-tz): ``useCalendarBounds`` and ``useBlockedSegments``
  now parse the wall-clock hour from the availability ISO string
  verbatim instead of routing it through ``new Date().getHours()``,
  which silently re-interpreted the timestamp in the browser timezone.
  Symptom: a clinic configured for ``9–14, 16–20`` in NY served to a
  Madrid browser rendered as a single ``15–20`` block (morning shift
  shifted into the afternoon, afternoon shift crossed midnight and was
  clipped). Hours are now always clinic-local regardless of browser TZ.
- fix(filters): the professional filter chip strip now scrolls
  horizontally instead of wrapping. With 50+ dentists the wrapped
  rows pushed the calendar grid below the fold, leaving only the
  afternoon visible. The chip strip is now bounded to one row with
  an ``overflow-x-auto`` track; the calendar reclaims its height.
- feat(ux): receptionist can create a new patient inline from the *Nueva cita* modal. The patient selector dropdown surfaces a ``+ Crear paciente "<query>"`` row when the typed name doesn't match an existing record; clicking it opens a 3-field mini-form (nombre, apellidos, teléfono) that POSTs to ``/api/v1/patients`` and auto-selects the created patient. Closes the 30-second "patient on the phone" workflow. See ``docs/features/agenda-quick-patient-create.md`` and ``docs/technical/agenda-quick-patient-create.md``.
- perf(scheduler): replace ``AppointmentDailyView`` overlap-grouping loop with a union-find DSU (extracted to ``composables/calculateOverlapGroups.ts``); pre-bucket appointments by professional once; switch the per-column template ``v-for`` to a Map lookup and add ``v-memo`` so dragging an appointment no longer re-renders the other columns.
- perf(scheduler): ``useBlockedSegments`` now fetches per-professional availability in parallel via ``Promise.all`` (was sequential ``for…of``).
- perf(bundle): wrap ``AppointmentCalendar`` / ``AppointmentDailyView`` / ``AppointmentKanbanView`` / ``AppointmentMobileDayView`` in ``defineAsyncComponent``; the initial ``/agenda`` payload only ships the active mode for the current viewport.
- refactor(dx): extract ``formatLocalDate`` to ``utils/date.ts`` and remove the five duplicate copies across agenda components and the page; new ``frontend/tests/agenda/calculateOverlapGroups.test.ts`` pins the DSU output against fixtures.
- refactor(types): drop the ``as unknown as Record<string, unknown>`` cast pattern in ``useAppointments`` now that ``useApi`` accepts ``object`` payloads directly.
- refactor(perms): migrate the hardcoded ``can('agenda.appointments.write')`` gate in ``UnconfirmedPanel`` to ``PERMISSIONS.appointments.write``.
- fix(isolation): declare ``odontogram`` in ``manifest.depends``. The
  service already imported ``Treatment`` to render appointment
  treatments — the dependency was real, just undeclared.
  ``KNOWN_VIOLATIONS`` allowlist trimmed accordingly.
  (``treatment_plan`` stays as a legit known violation because
  treatment_plan depends on agenda — declaring would cycle.)
- fix(isolation): ``Appointment.patient`` no longer uses
  ``back_populates="appointments"`` — the matching attribute was
  removed from the foundational ``patients`` module. The
  relationship stays one-directional (Appointment → Patient); code
  that needs the reverse side queries agenda directly.
- perf(appointments-list): count query now hits the same indexed
  filters directly instead of materialising a subquery — drops the
  list endpoint from O(rows × eager-load tree) to O(rows) once a
  clinic crosses ~10k appointments.
- docs(user-manual): reescribir pantallas con guía operativa (ES + EN).
- **Slot uniqueness now ignores terminal statuses.** Migration
  `ag_0004` rebuilds the partial unique index
  `idx_appointment_slot` with
  `WHERE status NOT IN ('cancelled', 'completed', 'no_show')`.
  Previously the index excluded only `cancelled`, so a finished
  visit kept reserving its `(clinic, cabinet, professional,
  start_time)` slot and a fresh checked-in appointment couldn't
  be assigned to that cabinet. Slot competition now only applies
  among truly active statuses.
- New frontend slot mount **`appointment.completed.followup`** in
  `AppointmentQuickActions.vue` (issue #62). After a successful
  transition to `completed`, agenda renders a follow-up modal whose
  body is filled by any sibling module registered into the slot
  (e.g. `recalls` "Schedule a recall?" prompt). Modal stays hidden
  when no module has registered into the slot — no behaviour change
  for clinics that don't install recalls.

- Week view (`AppointmentCalendar`) now paints `clinic_closed` ranges per
  day as a hatched overlay, matching the daily view. Late-start mornings,
  early-close evenings, midday gaps and fully-closed days are all
  visually blocked instead of looking bookable. Slot math extracted into
  the new `useBlockedSegments` composable; daily view refactored to use
  it, dropping inline duplication.
- `GET /api/v1/agenda/appointments` now accepts a `patient_id` filter.
  Previously the patient-detail Citas tab passed `patient_id` but the
  endpoint silently ignored it and returned the whole clinic's
  appointments. `AppointmentService.list_appointments` gained a
  keyword-only `patient_id` argument.
- Patient detail → Clínica → Citas: `AppointmentsMode` paginates with
  the shared `PaginationBar` at page_size=20, dropping the hard-coded
  page_size=100 single-page dump.
- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).
- Mobile agenda: surface free slots for quick emergency booking (#61).
  - New composable `useFreeSlots` computes busy/free/blocked timeline
    entries client-side from appointments + schedules availability.
  - New components `AppointmentMobileTimeline` and
    `AppointmentMobileDaySummary`. Single-track UX (one professional or
    one cabinet at a time), persisted in `localStorage`.
  - Min-duration filter chips (15/20/30/45/60+) hide noisy short gaps;
    short gaps render as faded pills.
  - Free-slot tap pre-fills the appointment composer with start time,
    duration and resource (professional or cabinet).
  - `AppointmentModal` now takes an optional `initialCabinet` prop and
    renders fullscreen on mobile with larger tap targets.

## 0.4.0 — initial documented version

- Appointment CRUD with full state machine.
- Cabinet assignment with `appointment.cabinet_changed` events.
- Visit-level notes via `AppointmentTreatment`.
- Kanban view backed by `kanban_service`.
