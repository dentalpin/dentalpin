# Changelog — patients_clinical module

## Unreleased

- fix(#2033): The legal guardian dialog offers search and direct entry. It suggests a field for unambiguous queries, flags missing phone numbers and shows validation errors beside the affected fields.
- fix: the Family window never offers or accepts the adult chosen in step 1 as a child (by id, or by name and phone when she is not linked) and warns, without forbidding, when a selected child is an adult.

- feat: add Family window (`FamilyWindowModal.vue`) and two backend endpoints: `POST /api/v1/patients_clinical/legal-guardians/apply` (idempotent bulk legal guardian apply up to 10 patients, revives archived rows, never overwrites a different guardian) and `GET /api/v1/patients_clinical/patients/{patient_id}/family` (derived siblings by normalized guardian DNI plus masked phone/address suggestions, clinic-scoped).
- feat: add legal guardian candidate lookup (`GET /api/v1/patients_clinical/legal-guardian-candidates` and `GET /api/v1/patients_clinical/legal-guardian-candidates/{source}/{source_id}`) across non-archived patients and active guardians on other records, with masked DNI in search results, deduplication preferring patient records, access logging on detail fetch, and keyboard-accessible autocomplete in `LegalGuardianForm.vue` with overwrite confirmation.
- fix(#1780): `GET /medical-history` returns a `version` and `PUT` answers 409 when the history changed after that version was loaded. Saving from an outdated page used to archive allergies, medications and diseases someone else had just added. The editor explains it and loads the current history; API clients that send no `version` keep the previous behaviour.
- fix(#1754): the medical-history editor's allergy rows and the summary card's allergy list label severity and type with `patients.medicalHistory.severity.*` / `allergyTypes.*` instead of printing the stored code; a value outside those keys is shown as stored.
- fix(#1676): patient alerts return `params` (name, week, medication, INR) next to the Spanish `title`, and the header chips and alerts banner label them in the UI language instead of printing the Spanish title.
- fix(#1268): `useMedicalHistory` and `usePatientAlerts` skip their request without `patients_clinical.medical.read`, so a role without it no longer gets a 403 toast.
- fix(#1151): updating an allergy (`name`, `severity`), medication (`name`), systemic disease (`name`, `is_controlled`, `is_critical`) or surgical history entry (`procedure`) with that field set to `null` is a 422 instead of a 500.

- fix(#1064): the emergency contact and guardian forms hand over incomplete edits for the API to refuse; they held them back, so the previous value (or a delete) was saved with a success toast.
- fix(#1045): `useMedicalHistory` saves only a history it loaded and gives every patient a fresh default. A failed or unfinished load let Save wipe the history, and shared default arrays carried entries into the next patient.

- Audit authenticated views of the medical history and patient alerts. (#903).

- fix(#793): allergy `severity` accepted any string, and a value such as
  `severe` or `High` was stored and raised no alert, since only `high` and
  `critical` do. Create, update and the medical history bulk replace now answer
  422 for anything outside `low`, `medium`, `high` and `critical`. Rows
  already stored with another value stay readable, but a bulk replace that
  resends one answers 422 until it is corrected.
- fix(#740): clearing an optional input and saving answered 422, because a
  cleared input sends `""` (Nuxt UI's `UInput` keeps `""` even for
  `type="number"`). Affected: the medical history's pregnancy week, INR
  value, last INR date and surgery date, and the emergency contact's and
  legal guardian's e-mail. A `mode="before"` validator now reads a blank
  string as `None` on exactly those fields.
- fix(security): the four list helpers (`list_allergies`,
  `list_medications`, `list_systemic_diseases`, `list_surgical_history`)
  and both 1:1 getters (`get_emergency_contact`, `get_legal_guardian`)
  now filter by `clinic_id`, and the bulk replace archives only rows of
  the caller's clinic. Completes SEC-06 in this module after the five
  id-only getters were scoped; the routers already verified the parent
  patient, so this is defence in depth, not a reachable-leak fix.

- docs(#707): CLAUDE.md claimed `/api/v1/patients-clinical/`; the real
  prefix is `/api/v1/patients_clinical/`.
- fix(#697): the alerts banner's expand/collapse aria-label
  (`common.expand` / `common.collapse`) existed in no locale file, so
  screen readers got the hardcoded Spanish "Expandir" / "Contraer" in
  every language. Both keys added to all 12 host locales.

- fix(#631): the alerts banner's overflow badge rendered
  `+2 common.more` — `common.more` exists in no locale file. It now uses
  one interpolated host key, `common.andMore` (`+{count} more`), so the
  count and the word stay in the locale's own order instead of being
  concatenated in the template.

- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- fix: the five clinical getters (`get_medical_context`, `get_allergy`,
  `get_medication`, `get_systemic_disease`, `get_surgical_history`) now
  filter by `clinic_id` (signatures take it explicitly); the aggregates
  `build_medical_history` / `compute_alerts` thread it through.
- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).

- fix(data): deletes are now soft-deletes (audit DATA-01). `delete_*`
  sets `status = "archived"` instead of hard-deleting; lists show only
  active rows, gets still return archived rows for history, contact
  upserts revive, and the bulk replace archives the superseded set.
  New `status` column (`pc_0003`, existing rows backfill `active`).
  The 1:1 contact GETs answer `data: null` for an archived row so the
  patient page does not resurface a removed contact.

- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- fix(#274): `saveMedicalHistory()` publishes a `patients_clinical` tick
  on the host data bus (ADR 0021) after a successful PUT, and
  `usePatientAlerts` subscribes to it. The header alert chips no longer
  keep showing a deleted allergy — or hide a just-added critical one —
  until a full page reload; any other module rendering into the patient
  header refreshes off the same tick.
- Added nullable `reference_id` UUID to `Allergy`, `Medication`,
  `SystemicDisease`, and `SurgicalHistory` (migration `pc_0002`),
  exposed in the Create/Update/Response schemas. It is a loose link —
  a plain UUID column with **no DB-level FK** — to rows in the optional
  `medical_reference` module's lookup lists, set by its searchable
  comboboxes when they're registered into this form's name-input slots.
  The module stays fully standalone if `medical_reference` is not
  installed or is uninstalled: entries created from plain free-text
  inputs simply keep `reference_id = null`.
- `MedicalHistoryForm.vue` now exposes an extension point per history
  name input (`patients_clinical.medical_history.{allergy,medication,
  disease,surgery}_name`) rendering the existing plain input as
  fallback. This module does not import any other module's component —
  consumers register into the slots.
- fix(#184): type-check clean — `UAccordion :ui.item` is a class string in Nuxt UI v4 (the border/margin classes were not applied), `getSeverityColor()` returns `UiColor`, allergy rows key by index (entries have no `id`).
- refactor(types): drop the ``as unknown as Record<string, unknown>`` cast in ``useMedicalHistory`` now that ``useApi`` accepts ``object`` payloads.
- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).

## 0.1.0 — initial

- Normalized medical history, allergies, medications, emergency contacts.
- `patient.medical_updated` event for the timeline.
- Role-scoped permissions: hygienists read-only on medical, write on emergency.
