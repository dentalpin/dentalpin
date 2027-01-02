# Changelog — treatment_plan module

## Unreleased
- refactor: `validate_bookable_items` accepts no patient (an appointment without one); every item is refused then.
- fix: `PATCH /treatment-plans/{id}/status` only completes a plan whose items are all completed or cancelled, or archives a completed one. Confirm, reopen, close and reactivate answer 400 and name their own endpoint; a plan becomes active when its quote is accepted.
- feat(#2034): delete draft, pending, active and closed plans, not only drafts. The deletion preview returns `blockers` (`status`, `budget_accepted`, `booked`) and the delete answers 409 while one applies; the screen explains them. The trash button is also in the plan's menu. A patient's plan list breaks `created_at` ties by `plan_number`, so imported plans no longer shuffle.
- feat(#1948): register the "plans without an appointment" counter of the Home Pending card from the module (`registerPendingCounter`).

- fix(#1840): subscribe to `odontogram.treatment.deleted` (transactional) and refuse direct odontogram deletion (409) when the treatment belongs to a live treatment plan or a completed plan item; internal plan cleanups pass `check_links=False`.

- fix(#1915): Plan list searches ignore case and accents in patient names and plan titles.
- fix(#1951): a surface edit on a planned treatment in the classic odontogram (`odontogram.treatment.surfaces_changed`) reprices the plan item's pending sessions and replaces the draft quote line with the new surfaces and price; on a locked plan it is refused with 409 `Plan is locked by an active budget`.
- fix(#1953): `treatment_plan.treatment_added`, `treatment_removed` and `budget_sync_requested` carry `user_id` (the acting user), so the activity journal names who changed the plan.
- feat(#1963): Preview session earnings before deleting a plan. Keep them by default or explicitly remove unprotected entries.

- fix(#1839): distinguish loose treatments from confirmed plan lines in the unified odontogram. Only loose planned treatments without a budget item can be removed, through the existing treatment DELETE and a confirmation focused on Cancel. Existing/performed treatments remain read-only. Hide the empty message when loose planned or existing treatments are listed.
- feat(#1778): register `UnifiedOdontogramView` on `patients`' `patient.diagnosis.view` slot (`id: treatment_plan.patient.diagnosis.view`, preloaded without flicker under `plans.read`), move the clinic toggle to **Settings › Clinical › Single odontogram** (`registerSettingsPage`, `admin.clinic.write`), align "Mark as performed" with the #1813 confirmation modal (`PerformedTreatmentFields`, `useVisitProfessional`, editable amount with `odontogram.treatments.price_override`), and translate all `treatmentPlans.unifiedOdontogram.*` keys across 13 locales.
- feat(#1778): the unified odontogram view gets a Quote card: the dentist confirms the draft plan (`plans.confirm`, unchanged), reception presents the quote by hand (`POST /budget/budgets/{id}/send`, `send_method: manual`, needs `budget.write`), and links lead to the quote (edit amounts, accepted in clinic with its signature) and to the patient's payments. `useUnifiedOdontogram` gains `confirmPlan`, `presentBudget` and `quotedPlan`. No new permission.
- feat(#1778): `UnifiedOdontogramView` and `useUnifiedOdontogram`: one chart where the dentist notes what the patient needs (lines go into one draft plan), records "already had it" without a plan, changes surfaces, removes a line and marks it performed with the existing perform flow. Two tabs creating the first draft at once converge on one plan (the newer empty draft yields). Per-clinic opt-in `unified_odontogram_enabled` (configured in Settings › Clinical › Single odontogram); off by default. Bridges and splints are not in the view yet.
- feat(#1778): persist the clinic opt-in for the unified odontogram and serialize patient draft-line operations, including surface replacement and cleanup after failed writes.
- feat: the post-completion prompt (`MarkPerformedFollowupPrompt`) says which instalment or session of a multi-session treatment the next "mark as performed" will complete, with its amount (`Next instalment: 3 of 12 · 120.00`, or `Next session: 2 of 3 · <stage>` for treatments done in stages with different amounts). Label and amount come from the lowest-sequence pending session, the one `complete_item` completes. Frontend only; the completion logic is unchanged.
- fix: a plan line whose treatment was deleted from the odontogram stays `pending` and was still offered when booking an appointment. The appointment treatment selector now skips such lines (`TreatmentBrief` exposes `deleted_at`) and `validate_bookable_items` rejects them ("was removed from the odontogram"). The line itself is untouched.
- feat(#1777): bridge diagnosed conditions into draft treatment plans without double charting. Creating a plan in `TreatmentPlanModal` now lists uncovered diagnoses with editable suggested treatments inheriting tooth and surfaces (hidden when no uncovered diagnoses exist), and `UncoveredDiagnosesStrip` inside an unlocked draft `PlanDetailView` surfaces remaining unplanned diagnoses with hover-linking and one-click addition. Coverage considers planned therapeutic treatments, live plan items, and performed therapeutic treatments whose clinical time (`performed_at || recorded_at`) is at or after the diagnosis (so older restorations do not hide secondary caries, while subsequent fillings or extractions cover the finding), requiring the union of covered surfaces to include every diagnosed surface. For `root_canal_full` suggestions, tie-breaking prefers the FDI tooth-matching catalog code (`ENDO-UNI` for incisors/canines and lower premolars, `ENDO-BI` for upper premolars, `ENDO-MULTI` for molars, `ENDO-PED` for deciduous teeth) before falling back to exact `internal_code`/`odontogram_treatment_type`, catalog `sort_order`, and localized name — leaving the checklist row unchecked if multiple custom endodontic items tie without those codes. Failed `addItem` calls roll back the newly created planned treatment. Frontend only; no backend or migration changes.
- feat: `POST /treatment-plans/{id}/items` accepts an optional `installment_unit_price` (> 0, 2 decimals, requires `installments`) to set the agreed price of each instalment instead of the catalog price (e.g. a patient who keeps an old monthly fee). It needs `odontogram.treatments.price_override` (403 otherwise). Sessions, the item total, draft-quote lines (`N × P`) and the production booked on completion use that price; `PUT …/installments` keeps it.
- fix(#1760): the "Log contact" modal labels its channel options through i18n (`treatmentPlans.modals.contactLog.channels.*`, all locales); they were hardcoded Spanish in every language. Stored values (`call`, `whatsapp`, `email`, `in_person`, `other`) are unchanged.
- feat(#1698): recurring plan items with a number of instalments (2–120), only for catalog items flagged `is_recurring` (otherwise 400 on add, and on change to more than 1). `POST /treatment-plans/{id}/items` accepts optional `installments` and `installment_labels` to create one line priced `N × P` with `N` pending sessions of `P` labelled `"k/N"` (i18n). New `PUT /treatment-plans/{id}/items/{item_id}/installments` (`treatment_plan.plans.write`) adjusts `N` on pending items via the existing session/repricing services: adds trailing pending sessions, removes only trailing pending sessions, leaves completed sessions untouched, refuses going below completed sessions (400), and syncs any linked draft quote. Plan→budget generation and sync emit `quantity = N, unit_price = P` for recurring instalment lines while keeping regular and catalog-staged items at `quantity = 1`.
- feat(#1688): set browser tab titles for `/treatment-plans` (`Treatment Plans · DentalPin`) and `/treatment-plans/[id]` (plan number, falling back to the section title while loading).
- feat: pipeline rows of `do_not_contact` patients show a "Do not contact" badge and no Call / WhatsApp buttons. They stay listed: the tabs also hold internal work. Pipeline rows return `patient.do_not_contact`.
- fix(#1646): `list_pipeline` leaves out plans of archived patients (`patients.status = 'archived'`) in every tab and in the total, as `patients/CLAUDE.md` asks of call/outreach lists; restore brings them back. `do_not_contact` is not filtered yet.
- refactor(#1654): `_snapshot_sessions_from_catalog` is now public as `snapshot_sessions_from_catalog` so `migration_import` builds imported items' sessions with the same helper as `add_item`. No behaviour change.
- feat(#1606): completing an item or session accepts `performed_by`; without it the performer defaults to the line's (or plan's) assigned professional, then the appointment's professional (appointment completion), then the current user if a professional, then the current user. Invalid performer returns 422. `item_session_completed` gains `performed_by` and `recorded_by`. The appointment follow-up prompt has a "Performed by" selector.

- feat(#1658): Link selected planned odontogram treatments to an editable plan in one transaction. Reuse the original treatments and sync draft quote lines through the existing item events. Repeated treatment IDs in a single request return 422.

- fix(#1559): the treatment plans list goes back to page 1 when the status filter changes; it kept the current page, so filtering from page 3 showed "no plans" with no pager to get back. A search change also asks for page 1 once instead of twice.
- fix(#1565): `DELETE /treatment-plans/{id}` only deletes a draft plan whose quote is not accepted (409 otherwise) and cancels its linked draft/sent quote (no `budget.cancelled` echo), so the patient can no longer sign a quote for a deleted plan. The plan list reloads instead of showing a success toast when the delete fails.
- fix(#1507): a cancelled item stays off every quote built from the plan: "Generate budget", the draft quote made when a reactivated plan is confirmed (and its estimated total), and "Sync budget".
- fix(#1118): cancelling every session now cancels the item, removes its unused planned odontogram treatment, and earns no payment. Active plans complete when all items are completed or cancelled; non-active plans reject cancellation of the last pending session with 409. Accepted quotes remain unchanged, cancelled items stay visible and are included in reorder data, and plan-list totals exclude cancelled items. The UI confirms when cancelling the last pending session would cancel the whole treatment.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1332): the draft plan card in the patient file offers Confirm (`ConfirmPlanModal` → `POST /confirm`, shown with `plans.confirm`) instead of "Activate", which sent `PATCH /status` `active` and always failed with 400.
- fix(#1335): accepting the quote now runs the completion check, so a plan whose items were all performed while it was pending ends `completed` instead of staying `active`.
- fix(#1333): closing a plan cancels its linked draft/sent quote (no `budget.cancelled` echo), so the patient can no longer sign it; accepted quotes are left alone.
- fix(#1337): a quote regenerated on an active plan leaves out completed items, and accepting it reprices the pending sessions
- fix(#1272): `PlanTreatmentList` takes the plan's `patientId` and passes it in the `odontogram.condition.actions` slot ctx.
- fix(#1245): the plan list and pipeline searches: a typed `%` or `_` now matches literally, as in payments (#1033). `%` used to list every row, and `ana_lopez` also matched `ana.lopez`.
- fix(#1276): the plan auto-close cron reads each clinic's threshold inside that clinic's error handling; a stored `null` or invalid value uses the 30-day default instead of stopping the job for every clinic.
- fix(#1270): the plan screen gates Confirm, Cancel plan, Reactivate, item edits and the other actions on the permission each route requires, instead of one `readonly` flag (unset on the standalone page, derived from `odontogram.write` in the patient file).
- fix(#1185): `on_appointment_completed` completes items of an active plan ticked `completed_in_appointment` through `complete_item` (next pending session, `item_session_completed`, finalize/perform on the last one) instead of writing `item.status`; items of a non-active plan keep the direct status flip.
- fix(#1178): pipeline quote total and confirm-plan estimated total use the clinic currency instead of a literal €; the pipeline quote status is translated.
- fix(#1161): pipeline rows return the patient's `phone` (`PipelinePatientBrief`), so the Call / WhatsApp quick actions render.

- fix(#1038): the plan list takes `search`, and both it and the pipeline search match number, title and patient name term by term.
- fix(#1034): reactivating a closed plan (by hand, or by accepting a re-sent quote) restores the planned treatments that closing took off the chart; closing through a status change stamps `closed_at` too.

- fix(#1073): adding a treatment that is already on a plan answers 409 naming that plan instead of a 500; the UI shows a translated message
- fix(#897): completing the last session finalizes the item even when its treatment was already marked performed on the odontogram. Since #893 it answered 400, and the item stayed pending for good.
- fix(#867): editing, adding or deleting a session is refused (409) while the plan is locked by a `sent`/`accepted` budget, like item edits. Sessions are repriced to the accepted line and payments books their amounts, so changing them afterwards booked a different total than the patient accepted.
- fix(#868): adding a manual session (`POST .../items/{item_id}/sessions`) was always a 500. The new session had no `id` until flush. `add_session_manual` now flushes.

- feat: `CatalogItemBrief` exposes `default_duration_minutes`, so the appointment modal can derive duration from the catalog.
- fix(#856): creating a plan checks `assigned_professional_id` with `_validate_professional_in_clinic`, as update and add-item already did. An unknown id was a 500; another clinic's dentist (or a non-professional member) was stored, shown on the plan, and made every later item fail with "Invalid professional for this clinic". Now 400.

- fix(#779): the plan number's year is the clinic's year, not the server's UTC year (New Year's Eve gave the wrong year).
- fix(#768): every `SELECT … FOR UPDATE` in this module now re-reads the locked row (`populate_existing`). A locking select on a row already in the session returned the cached instance with its pre-lock values. A guard test now enforces this across the tree.

- fix(#774): confirm, reopen, close, reactivate and the PUT status change lock the plan row (and its linked budget's first, the order a budget transition takes) and re-read the status before checking it. Two confirms at the same moment both passed the draft check on their unlocked plan and both ran: the second now gets "Cannot confirm plan in status 'pending'".

- fix(#770): **Generate budget** clicked twice at the same moment created two budgets for one plan (or answered 500). The route now locks and re-reads the plan's `budget_id` before checking it, so the second click answers 400 "Plan already has a budget linked".

- fix(#750): removing a plan item that was booked into an appointment
  answered 500 (`appointment_treatments` references it through an FK
  without ondelete). While the appointment is live the removal answers
  409 and asks to unlink it in the appointment first; links to cancelled
  appointments are removed with the item.
- fix(#730): the pipeline tab pager never changed page. It used the Nuxt UI v3 `UPagination` binding (`:model-value` / `@update:model-value`, `:page-count`); it now binds `:page` / `@update:page` / `:items-per-page`.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix: date-only fields (`YYYY-MM-DD`) are parsed as local midnight
  (`parseDateOnly`, host `utils/wallClock.ts`) instead of `new Date(s)`, which
  is UTC midnight and rendered every such date one day early in zones behind
  UTC — all of the Americas.
- fix(#718): `valid_from` on a plan-generated quote and the auto-close cron's
  threshold use each clinic's calendar date instead of the server's (UTC).
- docs(#711): `treatment_plan.items_reordered` was missing from the
  Published table.
- docs(#707): CLAUDE.md claimed the routes mount at
  `/api/v1/treatment-plans/`, which answers nothing — the prefix is
  `/api/v1/treatment_plan/` and the paths listed under it are relative,
  so the detail endpoint is `/api/v1/treatment_plan/treatment-plans/{id}`.
  That reading is what produced the broken call fixed in #699.
- fix(#699): the post-visit "mark the leftover linked treatments
  performed" prompt (#207) listed nothing, ever. It fetched the
  appointment detail from `/api/v1/appointments/{id}`; agenda mounts that
  route under its own prefix (`/api/v1/agenda/appointments/{id}`), so the
  404 landed in the component's `catch` and it rendered its empty state
  after every completed appointment.

- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- refactor: the nine `event_bus.publish` call sites that named their event
  with a string literal now use the matching `EventType` constant
  (`treatment_plan.created`, `.status_changed`, `.treatment_added`,
  `.treatment_removed`, `.treatment_completed`,
  `.budget_sync_requested`). Identical strings, so no behaviour change —
  but a typo in a literal publishes to nobody and raises nothing, and
  this module was the only one still publishing that way. A new guard,
  `tests/test_event_name_constants.py`, fails on any literal publish
  under `app/`.

- fix: `auto_close_expired_plans` (the daily 03:00 cron) raised
  `UndefinedColumnError` on its first statement and closed nothing, ever.
  It selected clinics with `WHERE deleted_at IS NULL` and `clinics` has no
  such column. Now an ORM query, so a missing column is a test failure
  rather than a 03:00 log line. Two tests execute the job — the existing
  scheduler test only asserted its id.

- fix(#590): the professional-membership validation tolerates duplicated
  membership rows (`.limit(1)` existence read, same fix as #598 for
  orthodontics). `clinic_memberships` has no unique `(clinic_id, user_id)`
  constraint, so a duplicate used to 500 with `MultipleResultsFound`.
- feat(#232): sidebar entry grouped under the Clinical header (`nav.section` "clinical").
- refactor(#337): owns `AppointmentTreatment` (`appointment_treatments`) — the NOT NULL planned-item FK always made it the plan's visit bridge; the model's backref installs `Appointment.treatments`, the provider gained `attach_planned_items`/`visit_note_row`, and all three of the table's FKs are now declarable. No schema migration; future ALTERs live on the tp branch.

- refactor(#126): plan-item names resolve catalog names through the shared `app.core.i18n_names.catalog_name` helper.

- fix(#325): the attachment-owner and planned-work registrations moved from import time to `on_activate()` (ADR 0020) — they now go live only while the module is installed.

- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).


- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- refactor(#309): implements agenda's planned-work contract in `agenda_provider.py`, registered at import time — this direction is declarable (`agenda` ∈ depends), agenda's wasn't (manifest cycle).

- fix(#101): removing a plan item asks for confirmation naming the treatment.

- feat(#207): the plan header links to the draft quote while the plan is `pending` (and the confirm toast carries a "view quote" action); *Programar cita* opens the appointment modal with the plan's pending treatments preselected (`?new=1&plan_id=`); a post-appointment follow-up prompt lists linked treatments the visit left unmarked and completes them in one click.

- fix(#108): confirmed plans (`pending`) stay schedulable — the appointment treatment selector now fetches `active`+`draft`+`pending` plans, and items from a `pending` plan carry a "quote awaiting acceptance" badge so reception knows they're booking ahead of the acceptance.

- i18n(#131/#275): treatment names from catalog names fall back to any
  non-empty translation after `es→en→fr→pt→ta` (items created under
  core-only locales like de/hu).

- feat(#177): `NewBudgetPlanHint` registered into `budget.new.form` — the new-quote form warns when the patient has a draft/pending plan without a quote and links to it.
- fix(#177): `link_budget` validates terminal quotes, a plan that already has a live quote, and a quote already linked to another plan (400 instead of a unique-violation 500).
- fix(UX): non-tooth treatments (limpieza dental, primera visita,
  radiografía panorámica…) can now be added to a plan from the detail
  view — the "Boca completa" tab of the treatment bar receives the full
  global catalog (see catalog/odontogram changelogs for the mechanism).
  Demo seeds now write these plan treatments with their real
  `scope`/`arch` and `clinical_type="other"` instead of fake
  tooth-scoped `filling_composite` rows.

- fix(#184): the layer type-checks clean under `nuxt typecheck`. Real
  bugs behind the type errors: `TreatmentPlanStatus` now matches the API
  (`pending`/`closed` instead of the phantom `cancelled`), toasts use
  Nuxt UI v4 semantic colours (`error`/`success` — they rendered
  uncoloured), `TreatmentPlanResponse` exposes `closure_reason` /
  `closure_note` / `closed_at` (the reactivate dialog read `undefined`),
  `TreatmentBrief` exposes `notes` (migrated treatments' legacy label was
  never shown), and `PlansMode` "activate" no longer calls an
  out-of-scope helper.
- fix(#183): the seven event handlers are transactional (ADR 0019). `on_appointment_completed` was reading `completed_in_appointment` flags the publisher had only flushed, so it closed nothing. The `SKIP LOCKED` in `on_treatment_performed` is gone — it only existed to dodge a deadlock between the handler's own session and the publisher awaiting it.
- fix(sessions): accepting a quote now reprices the plan's pending
  sessions to the accepted line amounts (line + global discount, ex-tax),
  so `item_session_completed` — and the payments earned ledger — book the
  discounted price instead of the catalog price (issue #167).
- fix(workflow): completing a session/item now requires the plan to be
  `active` (400 otherwise); the UI hides the action until the quote is
  accepted. Plan lists show the catalog price struck through next to the
  effective (session-sum) price when the quote discounted it.
- chore(ui): removed the unused `TreatmentPlanDetail.vue` component.

- i18n: add `ta` fallback to plan item name resolution in service
  layer so Tamil-localized treatment names display correctly.
  
- fix(workflow): plan ↔ budget lifecycle desync (issue #162).
  `confirm` now relinks `budget_id` whenever the provisioned budget
  differs — a reactivated (or renegotiated) plan gets a fresh quote
  instead of staying tied to the rejected one. New handlers: consume
  `budget.cancelled` (pending → draft via the new `reopen_from_budget`)
  and `budget.superseded` (repoint `budget_id` to the resent version).
  `accept_from_budget` also revives a plan closed as
  `rejected_by_patient` (closed → active, publishing
  `treatment_plan.reactivated`) when the patient accepts the new quote
  version. `on_budget_renegotiated` now uses `reopen_from_budget` too,
  removing a latent deadlock (the old path cancelled the budget row the
  publisher's open transaction held locked). `reopen()` no longer 500s
  when the linked budget is expired, and the plan-lock rule is now
  "locked only while the budget is sent/accepted" — terminal budgets
  (cancelled/rejected/expired) no longer freeze the plan.

- fix(billing): multi-session items no longer double-charge on finalization.
  Completing the last session called `TreatmentService.perform`, whose
  `odontogram.treatment.performed` event carried the full item price —
  payments booked it on top of the per-session rows (2× the price).
  Finalization now calls `perform(publish_price=False)`. Symmetrically,
  `on_treatment_performed` (odontogram-first completion) now cancels the
  item's pending sessions so a late session-complete can't book on top
  of the full-price row.

- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- fix(ui): surface the API error instead of a generic toast in the plans list delete.
  `catch {}` discarded the server's message, so any failure read as
  "Error" with no way to tell what went wrong. Now via
  `errorMessage()` / `errorDetail()`.

- fix(lock): a **draft** budget no longer locks the plan — the lock now
  starts at `sent` (`_is_plan_locked`), when the budget becomes a
  patient-facing contract. `add_item` additionally accepts plans in
  `pending` (terminal states still refused); edits keep syncing into
  the draft budget via the existing `treatment_added`/`removed` events.
  UI mirrors the rule (`PlanDetailView.isLocked`,
  `TreatmentPlanDetail.canEditItems`). Users had to accept the quote
  just to keep choosing treatments (Telegram report, 2026-07-31).
- fix(professionals): professional validation now checks
  `ClinicMembership.is_professional` instead of `role IN (dentist,
  hygienist)` — see core migration 0006.

- i18n: add `pt` fallback to plan item name resolution in service
  layer so Portuguese-localized treatment names display correctly.

- i18n: add `fr` fallback to plan item name resolution in service
  layer so French-localized treatment names display correctly.

- refactor(scheduler): declare the ``auto_close_expired_plans`` cron job
  via ``get_scheduled_jobs()`` instead of being imported by name in
  ``app/core/scheduler.py``.

- feat(ux): ``PlanDetailView`` wires the new ``PlanNotesTimeline``
  ``item-hover`` event into the existing ``hoveredItemId`` highlight
  pipeline, so hovering or focusing a note in the timeline pulses the
  matching tooth/arch on the odontogram. Treatment-source notes resolve
  via ``itemByTreatmentId``; visit-source via ``itemByPlanItemId``;
  plan-level notes no-op.
- feat(sessions): plan items now own 1..N ``PlannedTreatmentItemSession``
  rows that capture the named, billable steps of a multi-session
  treatment (e.g. crown: "Toma de medidas" 200€ + "Colocación" 600€).
  Sessions are snapshotted from the catalog template at ``add_item``
  time (scaled if the treatment price overrides the catalog total) and
  are independent thereafter. New endpoints:
  - ``PATCH /items/{id}/sessions/{sid}/complete`` — publishes
    ``treatment_plan.item_session_completed`` (consumed by ``payments`` →
    earned ledger). Finalizes the parent item once all sessions are
    terminal and at least one was completed.
  - ``PATCH /items/{id}/sessions/{sid}/cancel`` — terminate a session
    without generating an earned entry.
  - ``PUT /items/{id}/sessions/{sid}`` — edit label/amount/notes on a
    pending session.
  - ``POST /items/{id}/sessions`` + ``DELETE /items/{id}/sessions/{sid}``
    — append/remove a session manually.
  The legacy ``PATCH /items/{id}/complete`` keeps working: it advances the
  next pending session. Migration ``tp_0006`` creates the new table and
  backfills one row per existing item.
- fix(events): ``on_treatment_performed`` handler uses
  ``SELECT FOR UPDATE SKIP LOCKED`` when looking up the matching
  planned item. Avoids a deadlock that surfaced as a client timeout
  on ``PATCH /treatment-plans/{id}/items/{id}/complete``: under the
  async-first event bus (sprint 3) the parent transaction held the
  row lock on ``planned_treatment_items`` and the handler — running
  inline before the parent commit, in a new session — blocked
  trying to update the same row. When the row is locked we skip
  silently; the originator's UPDATE drives the state transition.
- feat(plans): per-item assigned professional. `PlannedTreatmentItem` gains
  `assigned_professional_id` (FK to `users.id`, nullable). New items inherit
  the plan's doctor by default; the API and `PlanItemDoctorChip` lets the
  clinician override it (e.g. fillings by Dr A, endodontics by Dr B). When
  the plan-level doctor changes, the cascade is opt-in via a new write-only
  `reassign_pending_items` flag on `TreatmentPlanUpdate` — only pending items
  still pointing at the previous plan doctor are reassigned; explicit
  overrides and completed items are left alone. Migration `tp_0005` backfills
  existing items from the parent plan. Event payload
  `treatment_plan.treatment_added` now carries `assigned_professional_id`
  (additive, safe for the `budget` subscriber). Doctor reassignment bypasses
  the plan-lock guard (`_is_plan_locked`) — reassigning who performs a
  treatment doesn't change the patient-facing contract, so it stays
  available even after the plan is validated and the budget is active.
  Completed/cancelled items reject doctor changes (400) — the planned
  doctor is frozen at completion time. The completed-items section of
  `PlanTreatmentList` shows a read-only chip with the
  `assigned_professional_id` (the responsible clinician), not
  ``completed_by``: reception or an admin can mark items complete on
  behalf of the clinician and the chart's reference should stay on the
  treatment owner.
- fix(clinical/plans): treatment names in `PlanTreatmentList` no longer truncate with ellipsis and now take the full available row width — switched `truncate` to `break-words` and replaced the flex row with a `grid-cols-[1fr_auto]` layout so the name column grows deterministically into the free space before wrapping.
- refactor(perms): migrate hardcoded ``can('treatment_plan.plans.write')`` and ``can('clinical_notes.notes.write')`` strings in the treatment-plans page, ``PlansListPanel`` and ``VisitNotePanel`` to ``PERMISSIONS.treatmentPlans.write`` / ``PERMISSIONS.clinicalNotes.write``.
- perf(list): collapse the duplicated ``items → treatment`` eager-load
  chain in ``TreatmentPlanService.list`` into a single chain that
  attaches both ``Treatment.teeth`` and ``Treatment.catalog_item``
  through ``.options(...)``. Halves the SQLAlchemy batch queries
  per page.
- perf(cron): ``auto_close_expired_plans`` processes clinics
  concurrently behind an ``asyncio.Semaphore(5)`` instead of
  serially, so a slow clinic does not delay the rest of the run.
- chore(events): all publishers in this module now ``await
  event_bus.publish(...)`` — bus is async-first as of core sprint 3.
- docs(user-manual): reescribir pantallas con guía operativa (ES + EN).
- **0.2.0 (issue #55)** — `TreatmentMedia` model + `treatment_media`
  table dropped (migration `tp_0004`, depends on `med_0002`). Existing
  rows are migrated into `media.media_attachments` with
  `owner_type='plan_item'`; the legacy `media_type` enum maps onto the
  new `media_kind` / `media_category` / `media_subtype` columns on
  `documents`. Service methods `add_media` / `remove_media` and the
  `POST/DELETE /treatment-plans/items/{id}/media` endpoints are gone
  — clients call `POST /api/v1/media/attachments` with
  `owner_type='plan_item'` instead. New `owner_resolvers.py` registers
  the `plan_item` resolver with `media.attachment_registry` at module
  import time.

- Enrich `treatment_plan.treatment_completed` event payload with a
  `treatment_category_key` snapshot (issue #62, recalls). Allows
  sibling modules to map completed treatments to follow-up policies
  without importing catalog or treatment_plan models. Loaded via
  the existing `_treatment_loader` selectinload chain (now also
  pulls `catalog_item.category`); event-handler paths use a small
  helper query when the relationships aren't already loaded.

- Patient detail → Clínica → Planes: `PlansMode` paginates plans at
  page_size=20. `PlansListView` now exposes `page` / `total-pages`
  props and renders the shared `PaginationBar` below the grouped lists.
- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).
- Documented one string-literal event (`treatment_plan.items_reordered`)
  that is not yet in the `EventType` enum.

### Changed (frontend, 2026-04-30)

- Unified `Planes de tratamiento` and `Bandeja de planes` into a single
  page at `/treatment-plans` with six tabs (5 pipeline workflow tabs +
  `Listado`). The dedicated `/treatment-plans/pipeline` route and the
  `nav.pipeline` sidebar entry are removed; pipeline content is now
  reachable as the default tab on the merged page. Tab body extracted to
  reusable `PipelineTabPanel` and `PlansListPanel` components.

### Removed (2026-04-29)

- Legacy unlock flow (`POST /treatment-plans/{id}/unlock`,
  `TreatmentPlanService.unlock`, `treatment_plan.unlocked` event,
  ``Modificar plan`` button + modal). Superseded by the new workflow:
  ``Reabrir`` for ``pending`` plans and ``Renegociar`` from the
  budget UI for accepted budgets.

### Added (frontend, 2026-04-29 — PR2)

- Page `/treatment-plans/pipeline` (bandeja de planes) with five
  tabs powered by the new `usePipeline` composable. Search box +
  call/WhatsApp quick-actions per row.
- Workflow modals (`components/clinical/modals/`):
  `ConfirmPlanModal`, `ReopenPlanModal`, `ClosePlanModal`,
  `ReactivatePlanModal`, `ContactLogModal`.
- `useTreatmentPlans` gains `confirmPlan`, `reopenPlan`, `closePlan`,
  `reactivatePlan`, `logContact` actions wired to the PR1 endpoints.
- `PlanDetailView` exposes `Confirm` / `Reopen` / `Reactivate` buttons
  contextual to the plan status; the legacy "Cancel plan" button now
  delegates to the unified `ClosePlanModal` (closure_reason +
  closure_note).
- Navigation entry `nav.pipeline` linked to the bandeja.
- Status filter on the plans index updated to the new state set.

### Added (plan/budget workflow rework, 2026-04-29 — PR1)

- New plan states: `pending` (between confirm and accept) and `closed`
  (terminal non-completed state) with `closure_reason`, `closure_note`,
  `closed_at`, `confirmed_at` columns.
- Workflow transitions: `confirm` (draft → pending, auto-creates draft
  budget via direct call to BudgetService), `reopen`, `close`,
  `reactivate`, plus `accept_from_budget` / `reject_from_budget` for
  the budget event handlers.
- New endpoints:
  - `POST /treatment-plans/{id}/{confirm,reopen,close,reactivate}`
  - `POST /treatment-plans/{id}/contact-log`
  - `GET  /treatment-plans/pipeline` (5-tab cross-module bandeja).
- Granular permissions `plans.{confirm,close,reactivate}`.
  Receptionist role gains close + reactivate.
- Three new events with snapshot payloads:
  `treatment_plan.{confirmed,closed,reactivated}`. Subscribers
  (patient_timeline) consume payload data only — no cross-module ORM
  reads.
- `auto_close_expired_plans` cron (daily 03:00) — closes pending plans
  whose budget has been expired beyond the per-clinic threshold.
- Plan ↔ budget direct call carve-out: `confirm()` calls
  `BudgetService.create_from_plan_snapshot` synchronously (budget is
  in `manifest.depends`). Documented in CLAUDE.md.

### Removed

- Legacy `cancelled` plan status (migrated to
  `closed` + `closure_reason='cancelled_by_clinic'`).

### Removed (issue #60 — clinical-notes extraction)

- `ClinicalNote` and `ClinicalNoteAttachment` models, schemas, service
  (`notes_service.py`) and router endpoints. Ownership moved to the new
  `clinical_notes` module.
- `treatment_plan.{plan,item}_note_created` events (replaced by
  `clinical_notes.{administrative,diagnosis,treatment,plan}_created`).
- `note_body` and `attachment_document_ids` fields from
  `CompleteItemRequest`. The client now POSTs a follow-up note to
  `/api/v1/clinical_notes/notes` after a successful completion.
- `note_templates.py` (moved into `clinical_notes`).
- Frontend components `PlanNotesTimeline.vue`, `PatientClinicalNotesByPlan.vue`,
  `useClinicalNotes` composable. Replacement components are provided by
  the `clinical_notes` Nuxt layer with the same names so existing
  imports (`<PlanNotesTimeline />`) keep resolving.

## 0.1.0 — initial

- Treatment plan CRUD with status workflow.
- Items linked to catalog services and odontogram tooth treatments.
- Clinical notes at plan and item level with media attachments.
- Bidirectional sync with `budget` via events.
- Subscribes to `appointment.completed`, `budget.accepted`,
  `odontogram.treatment.performed`.
