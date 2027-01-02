# Changelog - orthodontics

## Unreleased

- feat(#1993): registers a provider for the agenda daily sheet with the orthodontic instalment (`9 of 18 done`), counted on the plan line linked to the case (gated by `orthodontics.cases.read`).
- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#1733): new READ tool `list_patient_ortho_cases` (wraps `OrthoCaseService.list_for_patient`, `orthodontics.cases.read`) returns a patient's case ids, so the copilot can call `get_ortho_case_status` / `register_ortho_control` on a case whose control is not overdue; only `list_overdue_ortho_controls` returned case ids before.
- fix(#1648): the case sheet's photo upload sends a `title` (file name without extension) and `media_category=clinical` to `POST /media/patients/{id}/photos`; it sent only `file` and `media_kind`, so every upload was refused (422, then 400) and nothing was attached to the case.
- fix: the patient summary's orthodontics card reads the patient from the slot's `ctx` prop; it read a `patientId` prop the summary never passes, so it listed every active case in the clinic and showed the same case on every patient's summary.
- fix(#1537): the new-control form's appointment picker leaves out the patient's cancelled and no-show appointments; it listed every upcoming one by date and time, so a cancelled visit looked like the next appointment.
- fix(#1526): a control saved for an archived patient's case no longer upserts the `ortho_review` recall (recalls now refuses archived patients); the control itself is still recorded.
- fix(#1504): the new-control form asks the agenda for the patient's upcoming appointments only (`start_date` = now), so its appointment picker still offers the next visit to a patient with more than 100 appointments; it used to read the oldest 100 and find none in the future.
- change(#1429): pausing a case also cancels its `ortho_review` recall; resuming it brings the recall back from the latest control.
- fix(#1429): moving a case to `finished` or `transferred_out` cancels the patient's pending `ortho_review` recall (kept while another of the patient's cases is still open); reopening a finished case brings it back from the latest control.
- fix(#1426): the case sheet shows the case's orthodontist, diagnosis notes and latest status note, and each control shows its aligner number and "other procedures"; the forms stored them but no screen displayed them.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix: a case created without `start_date` starts on the clinic's day, not the server's UTC day.
- fix: a control's `next_due` (case list, control responses, the `ortho_review` recall, the `control_registered` event) counts weeks from the control's day on the clinic's calendar. It took the UTC date, so west of UTC an evening control (20:30 in New York is past midnight UTC) was due a day late.
- fix(#1186): editing the latest control's next_control_weeks or performed_at now moves the ortho_review recall (same latest-control and paused rules as registration).
- fix(#1176): the cases list's overdue check reads `next_due` as local midnight (`parseDateOnly`), so west of UTC a case is no longer flagged overdue on its due day.

- fix(#1134): `PATCH /controls/{id}` with `procedures: null` and `PATCH /cases/{id}` with `appliance_type: null` are a 422; a null `procedures` used to be stored as JSON null and break the case's control list (500).

- fix(#1007): a back-dated control doesn't overwrite the wires set by a later one or move the next-control recall.

- fix(#990): `PATCH /controls/{id}` applies `register()`'s rules — 400 on a finished / transferred-out case, and a re-pointed `appointment_id` / `session_id` must be the case patient's appointment / a session of the linked plan item. It used to store any of them.

- fix(#948): the case-created, case-status-changed and control-registered events are published with `db=db`, so their timeline entries commit or roll back with the case.
- fix(#750): removing the plan item a case is linked to answered 500, because `fk_ortho_cases_item` had no `ondelete`. `ort_0004` recreates it `ON DELETE SET NULL`, so the case keeps its plan and loses only the item link, which `_annotate_case` already reads as "no installments". The uninstall roundtrip now targets `orthodontics@-4`.
- fix(#740): a control whose aligner-number input was typed in and then cleared saves. The cleared input sent `""`, which the `int` field answered with 422.
- fix: date-only fields (`YYYY-MM-DD`) are parsed as local midnight
  (`parseDateOnly`, host `utils/wallClock.ts`) instead of `new Date(s)`, which
  is UTC midnight and rendered every such date one day early in zones behind
  UTC — all of the Americas.
- fix(#718): the overdue-case list compares next-due dates with the clinic's
  calendar date instead of the server's.
- feat(i18n): Hindi (`hi`) locale for the module's frontend layer.
- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- fix (maintainer review, round 3): plan picker uses the correct
  `/api/v1/treatment_plan/...` prefix; item labels resolve from the
  plan detail (`names[locale] ?? names.es ?? first value`,
  `clinical_type` and `Item N` fallbacks); schedule modal has labeled
  inputs with the pending total shown and client-side total check
  (single toast via `errorToast: false`); session badges show
  `label · amount`; plan statuses translated, pickers full-width.
- fix (maintainer review, round 2): schedule generation replaces pending
  sessions and validates the total (`ort_0003` unique plan link answers 409
  on double-link); money is `Decimal` end to end; session labels come from
  the frontend; session pointers are validated; plan link/unlink/schedule/
  settings surface errors with toasts and unlink confirms; Collect shows
  only with payments installed + read; pickers show treatment names,
  translated statuses and upcoming appointments with time; dead validators
  removed; tool copy fixed and overdue total precedes the limit;
  `treatment_plan_id` unique (`ort_0003`).
- fix(#590): the clinic-membership checks behind control registration
  tolerate duplicated membership rows (`.limit(1)` existence read).
  `clinic_memberships` has no unique `(clinic_id, user_id)` constraint,
  so a duplicate used to 500 with `MultipleResultsFound`.
- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- fix(#522): the new-case `start_date` default read the UTC day instead of the
  local one. Now uses `toISODate`.
- fix (maintainer review): inbox shows the patient's name (batched, no
  N+1); "Month X" counts calendar months from `start_date`, not controls;
  new-case modal asks for start date and orthodontist; case selector uses
  `USelect :items`; procedure chips translated; load/save/upload errors
  toasted; "Register control" hidden on closed cases; status change gated
  on `cases.write`, photo upload on `attachments.write`; editing a control
  re-derives the in-mouth wires; dead validators/asserts removed.
- feat: explicit status machine (`VALID_TRANSITIONS`, issue #505 review):
  `transferred_out` terminal, `finished` reopens only to `active`;
  `finished_at` never cleared (re-stamped on re-finish), `reopened_at` stamps the
  explicit reopen path; status-changed event carries
  `previous_finished_at`.
- fix: the module ships a single migration: `reopened_at` is created inline
  in `ort_0001` and `ort_0002` is gone, while the module is still unshipped
  (free now, impossible after release). The uninstall round-trip therefore
  targets `orthodontics@-1`.
- fix: `ort_0001` declares `depends_on = ("pat_0003",)` for the
  `patients.id` FK (current precedent; convention tracked in #507).

- fix: current `useApi`/`USelect` contracts (`{ query }`, typed
  update handler) + import depth + `noUncheckedIndexedAccess`
  first-case guard in the layer.
- Follow-ups (issue #270): copilot tools `get_ortho_case_status` /
  `list_overdue_ortho_controls` / `register_ortho_control`, chip-catalog
  settings editor (`PUT /settings` + inbox section, `settings.manage`).
- Slice-b (issue #270): optional treatment-plan link (`treatment_plan_id`
  + `plan_item_id`, nullable for transfer patients), installment schedule
  generation through the plan session API, read-only installments widget
  data (counts only, ADR 0010), deep-link-only "Collect installment" to
  `/payments?patient_id=` (payments honors it on mount), recall upsert
  (`ortho_review`, paused freezes generation), appointment link +
  session audit pointer on controls, `transferred_out` plan-close
  suggestion flag.
- Slice-a (issue #270): cases with appliance/status lifecycle, per-visit
  controls with chip procedures + hygiene + next-control interval,
  "in mouth now" wire state, photo evolution via `ortho_case` /
  `ortho_control` media owners, chip-catalog settings seeds, inbox page,
  patient sub-tab + summary card.
