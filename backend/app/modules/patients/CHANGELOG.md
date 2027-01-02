# Changelog — patients module

## Unreleased
- fix: the patient page shows its return link only for a path of the app (`utils/inAppPath.ts`).
- fix: the home **Recent patients** widget shows the patient's **last visit** ("Last visit: today", "yesterday", "3 days ago") instead of the date the record was created, which read the same for every patient of an imported clinic. `GET /patients/recent` now returns `last_visit` (the date it already ranked by; `null` when nobody has a visit yet) via `PatientRecentResponse`; `PatientService.get_recent_patients` returns `(patient, last_visit)` pairs.

- fix(#2033): Saving an unchanged legal guardian closes the dialog without a request. Removing a guardian requires explicit confirmation, and rejected edits stay open for correction.

- feat(#2036): Copy legal guardian details into a patient billing draft after review, without changing issued invoices.
- feat: add **Family** entry points on the patient detail header actions menu (`PatientStickyHeader.vue`) and legal guardian card (`ContactInfoCard.vue`), mounting `FamilyWindowModal` from `patients_clinical`.
- fix(#1915): Escape LIKE metacharacters after folding so fullwidth percent, underscore and backslash stay literal.
- fix(#1942): the **Edit demographics** modal sends only the fields the user changed. It started from the page's copy of the patient and resent every field, so an email-only edit after the consent wizard saved ID, birth date or phone wrote them back as null.
- fix(#1953): `patient.created` carries `created_by` and `patient.archived` carries `user_id` (the acting user; the routes, the PUT archive path and the copilot tools pass it), so the activity journal names who created or archived the patient.
- feat(#1778): `ClinicalTab` exposes the `patient.diagnosis.view` slot (ctx `{ patientId, readonly? }`) so modules can replace the Diagnosis mode without `patients` importing them; when no entry matches, the classic `DiagnosisModeContainer` renders unchanged.
- fix(#1866): the patient record's Personal info and Contact cards always show gender, document, profession, workplace, notes and address, with an em dash when empty, instead of hiding the row.
- feat(#1875): contributes a provider to the global record search (`patients/search.py`) and the shared `name_match` helper the other providers use.
- fix(#1377): searches ignore case and diacritics: `rodriguez` finds `Rodríguez` and `munoz` finds `Muñoz`. New SQL function `search_fold(text)` (migration `pat_0005`, also created by `create_all` for tests) uses the `unaccent` extension when the database user can enable it and a built-in `translate()` table otherwise; `app.core.text_search.fold_contains` is the shared helper, used by `app.core.list_query.search_condition` (patients and leads) and by the patient-name matching of the invoice, payment, quote and treatment-plan lists (plan titles too).
- fix: the patient's budgets list no longer ends with a "View all budgets" link. It opened the clinic-wide `/budgets` list (the page ignores `patient_id`) and the card is already paginated over all of the patient's budgets. The `patientDetail.viewAllBudgets` i18n key is removed.
- feat: a first or last name that arrives entirely in capitals (`GARCÍA LÓPEZ`) is stored in name case (`García López`) by `PatientService.create_patient` / `update_patient`, so every path is covered (forms, CSV, intake, online booking, lead conversion, agent tools, importers). Conservative: mixed-case values, digits or symbols, non-Latin scripts, one or two letters, organisation words and `van`/`von`/`der`-style prefixes are left as typed; accents are never added. Retyping a stored name changing only its case on edit is kept (deliberate acronyms). See `app/modules/patients/names.py`.
- feat: the **Edit demographics** modal edits the patient's home address (street, city, postal code, province, country). The field was stored, imported and shown on the Contact card, but could not be changed after creation.
- feat(#1688): set browser tab titles for `/patients` (`Patients · DentalPin`) and `/patients/[id]` (privacy-safe first name + first surname initial, e.g. `María G. · DentalPin`, falling back to `Patients · DentalPin` while loading or on error).
- refactor: `secondary_phone_match` is public; telephony uses it for the caller match.
- fix(#1652): a phone-shaped search also matches each `secondary_phones` number on digits only (same trailing-9-digit rule as `phone`, through `app.core.list_query.phone_search_key` / `phone_digits_match`), as an `EXISTS` so counts and pages stay one row per patient. Caller recognition (telephony, WhatsApp) still matches `phone` only.
- fix(#1627): Describe billing overrides and show the patient address as a fallback only while the whole billing address is empty.
- fix(#1576): Keep document options readable when the patient has no document type selected. Align the adjacent gender selector with its field.

- refactor(#1553): the search clause (term by term, phone on digits) moved to `app.core.list_query.search_condition`, shared with leads; no behaviour change.
- fix(#1577): Last-visit sorting and recent patients include eligible performed treatments as well as completed appointments.

- Add optional labelled secondary phone numbers to patient demographics and the contact card. New migration `pat_0004` adds the nullable JSONB column `patients.secondary_phones`.
- fix(#1508): the CSV import creates patients with `send_welcome=False`, so `patient.created` still fires for every subscriber but notifications queues no welcome message for imported patients (as the DPMF importer since #1445).
- fix(#1447): use a POST list search for large patient ID intersections, including the debt filter.
- fix(#1373): a phone-shaped search (at least 6 digits, only `+`, spaces, `-`, `.` and brackets around them) also matches the stored phone on digits only, comparing the trailing 9 digits like `leads/matching.py`; `612345678`, `+34612345678` and `612 345 678` now find `612 34 56 78`. The new-patient form's duplicate warning (`PatientVisualSelector`) compares phones with the same trailing-9-digit key (`~/utils/phoneKey`) instead of only stripping spaces, dashes and brackets, so a country prefix or dots no longer hide the duplicate.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1332): `ClinicalTab` drops its no-op `plan-activated` listener; the plans mode no longer emits it.
- fix(#1245): the patient search and the city filter: a typed `%` or `_` now matches literally, as in payments (#1033). `%` used to list every row, and `ana_lopez` also matched `ana.lopez`.
- fix(#1270): the clinical tab no longer passes its odontogram read-only flag to the treatment plans mode; the plan view gates itself on `treatment_plan.plans.*`.
- fix(#1268): the patient page requests alerts only with `patients_clinical.medical.read` and hides the medical snapshot card without it.
- Allow callers to suppress the generic welcome notification while publishing patient creation.
- fix(#1187): `create_patient`/`update_patient` type `email` as `EmailStr`, like `PatientCreate`/`PatientUpdate`.
- fix(#1176): the Info card's date of birth (`formatPatientDate`) and the age (`computeAge`) parse the date-only value as local midnight (`parseDateOnly`) instead of UTC, so west of UTC the date no longer shows a day early and the age no longer flips the day before the birthday.
- fix(#1175): the personal info card formats the date of birth in the UI language instead of Spanish for every non-English locale.
- fix(#1151): `PUT /{id}` with `first_name`, `last_name` or `do_not_contact` set to `null` is a 422 instead of a 500.

- fix(#1114): CSV import no longer answers 500 on a row with more cells than the header (extra cells are ignored), and reads a column whose header has surrounding spaces.

- fix(#1064): the edit modal never sends a DELETE for a contact or guardian it didn't load.
- fix(#1045): the medical-history modal edits a copy (Cancel discards it) and can't save before the history loaded.
- fix(#1092): the patient edit modal no longer erases an address or billing address that has no street; it sends null only when every line is blank, and edits a copy so Cancel leaves the shown patient unchanged.

- Audit authenticated views of the patient record and extended details. (#903).

- `patient.updated` is now published with `db=db`, so its handlers run inside the update's transaction (ADR 0019). The first transactional subscriber is notifications, which cancels pending WhatsApp drafts when `do_not_contact` is set (#875). A failing handler now rolls the patient update back.

- fix(#836): the CSV import's duplicate check ignores upper/lower case in `national_id` and `email`. `Ana.Garcia@…` against `ana.garcia@…`, or a DNI letter in lower case, was not flagged, so the import created the same patient a second time. Patient search already ignored case. The check now reads the matching patients in two queries for the whole file instead of up to two per row (neither column is indexed): about 0.6 s → 0.07 s for 1000 rows against 1000 patients.

- feat(#819): an "Import from CSV" screen (`/patients/import`, "Import CSV" on the patient list, `patients.write`) wraps `POST /patients/import.csv`, which was API-only. It checks the file first (the endpoint's dry run) and shows the per-row errors and possible duplicates with a link to the matching patient. Then it imports, with an opt-in to import the duplicates too, and shows what was created and skipped. A template CSV can be downloaded. The committing request gets a 5-minute client timeout: 1000 rows take about 8 s, past the default 10 s on a slower server, and a retry after a client timeout would duplicate rows the duplicate check cannot match.

- fix(#573): the diagnosis mode container writes `clinicalMode=diagnosis`
  alongside `diagnosisView` when a sub-tab is picked, so the contextual
  help drawer's anchor rule also fires when entering the clinical record
  through the default mode (the URL carried no `clinicalMode` unless a
  mode switch had happened) instead of only on deep links.

- docs(#573): the patient detail page (en/es) gains a `#periodontogram`
  anchored section hosting the periodontogram help, absorbed from the
  deleted `periodontogram/screens/periodontogram-view.md`; the
  frontmatter now covers the periodontogram endpoints and permissions
  so docs coverage stays green.

- fix(#802): the personal info card shows "Prefer not to say" instead of the raw key `patients.gender.prefer_not_say`. The card and the sticky header now share one mapping from stored value to i18n key.

- fix: `PUT /patients/{id}` and `/extended` with `status` wrote the column directly, so `archived` and `active` skipped `patient.archived` / `patient.restored`: documents were neither archived nor restored, and imaging studies were not archived. They now go through `archive_patient` / `restore_patient`. Any other value answers 422 instead of being stored, and `null` leaves the status unchanged instead of answering 500. A status-only update no longer also publishes `patient.updated`.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix: date-only fields (`YYYY-MM-DD`) are parsed as local midnight
  (`parseDateOnly`, host `utils/wallClock.ts`) instead of `new Date(s)`, which
  is UTC midnight and rendered every such date one day early in zones behind
  UTC — all of the Americas.
- fix(#701): `PatientUpdate.status` (inherited by
  `PatientExtendedUpdate`) is capped at the column length (`VARCHAR(20)`)
  instead of 500-ing on the INSERT. The status vocabulary itself is still
  an unvalidated `str` — that is #679.

- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- fix(#473): `GET /patients` takes a repeatable `status` query
  parameter, so the Archived chip lists archived patients *alone*. The
  boolean `include_archived` could only ever say "active" or "active and
  archived", so archived-only was not expressible and the chip returned
  active rows too. `include_archived` still applies when no `status` is
  given, which keeps every existing caller on its current behaviour.

- fix(#473): clearing the status filter no longer springs back to
  Active, and an empty selection now means "no status restriction"
  (archived included) instead of silently staying filtered to active.
  The cleared state counts towards the active-filter badge, since it
  does change the result set.

- feat(#232): sidebar entry grouped under the Clinical header (`nav.section` "clinical").
- fix(#431 review round 3): intra-file repeats report
  `matched_on: "same_file"` with a null `patient_id` (documented
  en+es).
- fix(#431 review): `patient.restored` event (reverses the media
  archive cascade); duplicate detection (national id, else email +
  birth date) with `allow_duplicates` commit flag; `,`/`;` sniffing
  + DD/MM/YYYY dates; bounded upload reads; CSV agent tool dropped
  (HTTP-only).
- feat: CSV patient import — `POST /patients/import.csv` (dry-run default,
  commit with `dry_run=false`). Validation
  reuses `PatientCreate`; unknown columns ignored, 1000 rows / 1 MiB caps.
- feat: `POST /patients/{id}/restore` — restore a soft-archived patient
  (no-op when active; publishes `patient.restored`).

- fix(#326): the first-patient onboarding rule carries `permission: 'patients.read'`.

- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).


- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- fix: `last_visit` (list sort and `get_recent_patients`) counts **completed** appointments only, matching the patient-summary last-visit card's definition — a future booking or a cancellation no longer ranks a patient as recently seen (PR #251 review follow-up).
- chore: delete the orphaned `VisitSummaryCard.vue` (never mounted; superseded by the agenda-owned `NextAppointmentCard` + `LastVisitCard` on `patient.summary.cards`, #182) and its now-unused `patients.visitSummary.*` i18n keys in all five locales.

- fix(#206): `Patient.effective_billing_name` / `effective_billing_tax_id` — a DNI/NIE doubles as the invoice tax id when `billing_tax_id` is empty (passports don't); `has_complete_billing_info` follows the same rule. `PatientCreate` accepts `national_id` / `national_id_type` and the *Nuevo paciente* modal asks for the document. `?tab=info&edit=billing` deep-links to the billing modal (the old `?tab=billing` selected a tab that didn't exist).
- fix(#184): type-check clean. `PatientUpdate`/`PatientExtendedUpdate` are declared explicitly with `| null` (an explicit `null` clears the field — the section edit modal already relied on it); `ClinicalMode` moves to the shared types (the tab imported it from another module's `.vue`); the visit summary renders the treatment's localized `names` (`.name` never existed); the Administration → Budgets tab shows the linked plan number via `plan_number_snapshot` (the old `treatment_plan_id` check never rendered); `UAvatar :ui.text` is `fallback` in Nuxt UI v4.
- fix(#183): `patient.created` / `patient.archived` are published with `db=` so the notifications, recalls and media handlers see the row and roll back with it (ADR 0019).
- feat(onboarding): optional getting-started rule `first-patient` — suggests creating the first patient.

- fix(timezones): visit summary card renders appointment date/hour as
  clinic wall-clock (`parseWallClock`) instead of the device timezone.

- i18n: add Tamil translations for patient components and demo seed data

- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- i18n: replace hardcoded strings in patient components with `$t()`
  calls; add French patient names/contacts to demo seed data.

- fix(events): include `clinic_id` in the `patient.archived` and
  `patient.updated` payloads (audit event-bus #11, #95). Every event
  must carry the tenant per the multi-tenancy convention; the omission
  broke the media archive cascade and forced the recalls handler into an
  unscoped query.

- feat(agents): new copilot tool `update_patient` (WRITE) — updates a
  patient's contact data (phone, email) via `PatientService.update_patient`.
  Identity fields stay manual.

- fix(search): multi-term patient search. `PatientService.list_patients`
  now splits the `search` string on whitespace and requires **every**
  term to match **some** field (AND across terms, OR across fields),
  matching against `first_name`, `last_name`, the concatenated full
  name, `phone`, `email` and `national_id`. Fixes "Nombre Apellido"
  (and reversed "Apellido Nombre") returning no results — previously the
  whole input was one substring ILIKE'd against each field separately,
  so a name split across `first_name`/`last_name` never matched. Same
  fix reaches the copilot `search_patients` tool (shared service path);
  its arg description now tells the agent to pass the full name as one
  query. No frontend change — UI already routes through this service.

- feat(agents): expose `tools.py` for the copilot agentic layer —
  `search_patients`, `get_patient` (READ), `create_patient` (WRITE).
  Thin wrappers over `PatientService`; clinic-scoped; RBAC via existing
  `patients.read`/`patients.write`. Issue #81 Layer B.

- feat(ux): patient list default sort changed from ``last_name:asc`` to
  ``last_visit:desc`` so patients seen most recently surface first.
  ``last_visit`` is computed via a ``MAX(start_time) GROUP BY patient_id``
  subquery against the ``agenda.appointments`` table, LEFT JOINed with
  NULLS LAST so never-seen patients fall to the bottom. The patients
  module keeps ``depends = []``: the appointments table is referenced
  via ``sqlalchemy.table()`` rather than importing the ``Appointment``
  model — same workaround as ``get_recent_patients``. ``updated_at`` is
  also exposed as an opt-in sort field. Frontend sort menu order:
  Última visita, Apellidos, Nombre, Registro, Editado recientemente.
- feat(ux): ``PatientVisualSelector`` (shared) gains an inline "create patient" mode. When the typed query has no match and the user has ``patients.write``, a footer row in the search dropdown opens a 3-field mini-form (nombre, apellidos, teléfono). Submitting POSTs ``/api/v1/patients`` and emits the selection upward. Includes soft-duplicate phone lookup (debounced + ``AbortController``-cancelled) reusing ``GET /patients?search=``. No backend changes — feeds into the agenda's *Nueva cita* flow. See ``docs/features/agenda-quick-patient-create.md``.
- feat(ux): redesigned patient detail as a dashboard-first IA. The
  Resumen tab is now a grid of slot-driven smart cards (Plan, Próxima
  cita, Saldo, Diagnósticos, Historial médico, Acciones rápidas) plus
  the clinical-notes feed. A persistent ``PatientStickyHeader``
  replaces the dense left rail and stays visible across every tab.
  Mobile gets a ``PatientBottomActionBar`` with the three most-used
  actions (cita, cobrar, nota). Saves one click to Plan, Cobros,
  Próxima cita and Odontograma.
- feat(slots): exposes two new slot contracts: ``patient.summary.cards``
  (grid entries on Resumen) and ``patient.header.alerts`` (chips in the
  sticky header). The existing ``patient.summary.actions`` slot is
  preserved and now renders both in the sticky header and in the
  Quick-Actions card. Each smart card lives in (and is registered by)
  its owning module — ``patients`` keeps ``depends = []``.
- refactor: dropped ``PatientSummaryHero.vue`` and the legacy
  ``ActivePlanWidget`` / ``NextAppointmentWidget`` props pipeline. The
  page no longer reaches into agenda or treatment_plan APIs to compute
  widgets; each module fetches its own data inside its card.
- chore(shared): ``SegmentedControl`` accepts ``badge`` /
  ``badgeColor`` per option and a ``fullWidth`` mode so the
  Clínica/Administración sub-nav can surface contextual counts.
- refactor(perms): migrate the hardcoded ``can('payments.record.read')`` gate on the patients list to ``PERMISSIONS.payments.recordRead``.
- fix(isolation): drop the cross-module ORM coupling to ``agenda`` and
  ``patient_timeline``. ``Patient`` no longer declares
  ``relationship(back_populates=...)`` to ``Appointment`` /
  ``PatientTimeline`` (the foundational module cannot point at
  consumers) — the sibling side keeps a one-directional reference.
  ``get_recent_patients`` no longer lazily imports
  ``agenda.models.Appointment``; it reads ``appointments`` through a
  raw SQL fragment with the same fallback semantics.
- perf(list): drop subquery-count anti-pattern; count uses
  ``COUNT(Patient.id)`` over the same filter set as the data query.
- perf(indexes): new migration ``pat_0003_recall_filter_indices`` adds
  ``(clinic_id, status)`` and a partial ``(clinic_id)`` where
  ``do_not_contact = false`` so recalls / outreach list builders
  stop falling back to a full table scan once a clinic accumulates
  patients.

### Added (lists redesign, 2026-05-14)

- `GET /api/v1/patients` accepts new params: `patient_ids[]`, `city`,
  `do_not_contact`, `include_archived`, `sort=field:dir` (whitelist:
  `last_name`, `first_name`, `created_at`).
- New slots exposed on `/patients` list page: `patients.list.filter`
  (toolbar chip injection) and `patients.list.row.financial` (per-row
  cell injection). Payments module registers fillers for "Con deuda"
  toggle + debt badge.
- List page rewritten on `DataListLayout` + `FilterBar` +
  `useListQuery`. Card view <md, URL-synced filters, sort dropdown,
  status/city/do-not-contact filters.

- **`do_not_contact: bool` flag** added to the patient model
  (issue #62, recalls). Operational opt-out — patients with this flag
  set are excluded from the recalls call list and any future
  outreach automation. Defaults to `false`. Editable from the
  Demographics edit modal. Migration: `pat_0002`.
- New slot mount `patient.summary.actions` rendered on
  `PatientSummaryHero` so sibling modules (e.g. `recalls`) can
  contribute action buttons to the patient summary without modifying
  the patients module UI.
- New slot `patient.detail.administracion.payments` exposed inside
  `AdministrationTab` (ctx: `{ patient, patientId }`). Optional
  sub-mode "Pagos" appears in the segmented toggle only when the slot
  has at least one provider visible to the user — the `payments`
  module registers a panel here. Patients module stays free of any
  payments imports; the contract is the slot name alone. URL
  `?adminMode=payments` falls back to `budgets` when the slot is
  empty.

- Patient detail → Administración → Presupuestos: paginated (page_size=20).
  `AdministrationTab` now owns its own paginated fetch via the shared
  `PaginationBar`; the parent `[id].vue` no longer prefetches budgets.
- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).
- Issue #60: patient detail page lands on a new **Summary** tab by
  default (replaces Info as default; Info stays accessible via tab
  list and `?tab=info`). Summary renders `patient.summary.feed` slot —
  filled by the clinical_notes module.
- Removed left sidebar (`PatientQuickInfo`) from patient detail. All
  tabs now span full width. Sidebar widgets (avatar, status, alerts,
  contact strip, active plan, next appointment, emergency contact)
  collapsed into a new `PatientSummaryHero` rendered at the top of
  the **Summary** tab. The `patient.detail.sidebar` slot is preserved
  by re-mounting it inside the hero so community modules keep their
  extension point.
- **Summary** tab now uses a 2-column layout: a sticky left rail
  (`PatientSummaryHero`) and a main column for the clinical-notes feed.
  Other tabs (info, clinical, administration, timeline) keep their
  full-width layout.

## 0.1.0 — initial

- Patient identity model: name, contact, demographics, `status`.
- `/api/v1/patients/*` CRUD with soft-delete via archive.
- Events: `patient.created`, `patient.updated`, `patient.archived`.
- Permissions: `patients.read`, `patients.write`.
