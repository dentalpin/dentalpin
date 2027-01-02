# Treatment plan module

Patient treatment plans with budget + odontogram sync. **Heaviest
`depends` in the system** — this module is an integration hub. Read
this file before changing any cross-module flow.

## Unified odontogram

`GET /settings` reads `clinic.settings.unified_odontogram_enabled` with
`plans.read`. `PUT /settings` writes it with `admin.clinic.write`. An
absent key disables the feature. Administrators toggle it from
**Settings › Clinical › Single odontogram**
(`plugins/settings.client.ts` + `UnifiedOdontogramSettingsPage.vue`,
gated on `admin.clinic.write`).

`plugins/slots.client.ts` preloads `useUnifiedOdontogramSetting` for the
active clinic when `plans.read` is granted (seeding synchronously from
`currentClinic.settings` to avoid flicker) and registers
`UnifiedOdontogramView` on `patients`' `patient.diagnosis.view` slot
(`id: 'treatment_plan.patient.diagnosis.view'`). `patients` never
imports `treatment_plan` or knows about this setting.

`useUnifiedOdontogram` queues operations per clinic and patient. It loads
the newest draft and creates one only when a planned line is added.
Surface edits create a replacement treatment and plan item before removing
the previous item. The plan API snapshots catalog prices and sessions and
cleans up planned treatments when items are removed. A failed
compensation returns the exact treatment for review. An uncertain
removal is verified before rolling back its replacement. Marking a line
performed opens the same #1813 confirmation (`PerformedTreatmentFields` +
`useVisitProfessional`, optional `price` override with
`odontogram.treatments.price_override`) and calls
`PATCH /api/v1/odontogram/treatments/{id}/perform` once.

## State machine

```
draft ──confirm──► pending ──accept──► active ──complete──► completed
  ▲                  │                    │
  │                  │ rejected/expired   │ cancelled by clinic
  │                  ▼                    ▼
  └─── reactivate ◄──────  closed  ◄─────┘
                       (closure_reason)
```

`closure_reason` ∈ `{rejected_by_patient, expired,
cancelled_by_clinic, patient_abandoned, other}`. See ADR 0006 and
`docs/workflows/plan-budget-flow.md` (staff manual).

One extra edge (issue #162): a plan closed as `rejected_by_patient`
jumps straight back to `active` when the patient accepts a **resent**
budget version (`budget.accepted` on the new version) — the doctor's
original confirmation stands, so it skips draft/pending and keeps
`confirmed_at`. Other closure reasons never auto-revive.

## Public API

Routes mounted at `/api/v1/treatment_plan/` (the loader mounts every
module under `/api/v1/<module name>`; the paths below are relative to
it, so the detail endpoint is `/api/v1/treatment_plan/treatment-plans/{id}`).

- `GET   /treatment-plans`              — list; `treatment_plan.plans.read`
- `POST  /treatment-plans`              — create; `treatment_plan.plans.write`
- `GET   /treatment-plans/{id}`         — detail
- `GET   /treatment-plans/{id}/deletion-preview` — `plans.write`, read-only. Earned-entry counts plus `blockers`.
  Returns `count`, `total`, `protected_count`, `removable_count`,
  `removable_total` and `has_unlinked_invoices` for the plan's completed
  sessions. Amounts are decimal strings in the clinic currency.
- `PUT   /treatment-plans/{id}`         — update; status transitions
- `GET   /treatment-plans/patient/{patient_id}/unplanned-treatments` — `plans.read`. Planned, non-deleted treatments without a plan item, including checks against closed and deleted plans.
- `POST  /treatment-plans/{id}/items/bulk` — `plans.write`. Reject repeated treatment IDs in the request schema (422). Lock the selected treatments in ID order, check planned status, then call `add_item` in selection order inside one savepoint. This includes session snapshots and draft quote sync (#1658).
- `POST  /treatment-plans/{id}/items`   — add item from catalog or odontogram tooth treatment. Accepts optional `installments` (2–120) and `installment_labels` to create one line priced `N × P` with `N` equal pending sessions of `P` (#1698); only for catalog items with `is_recurring` ("Allows instalments"), otherwise 400. A Treatment already on any plan item (`uq_planned_item_treatment`, closed and deleted plans included) answers 409 `treatment_already_planned:<plan_number>` (#1073); the composable turns it into `treatmentPlans.errors.treatmentAlreadyPlanned`.
- `PUT   /treatment-plans/{id}/items/{item_id}/installments` — `plans.write`; adjust instalment count (1–120) on an unlocked pending item via the session services, keeping completed sessions untouched, refusing `< completed_count` (400) and `N > 1` on items whose catalog item is not `is_recurring` (400), repricing to `N × P`, relabelling pending sessions `k/N`, and syncing any linked draft budget (#1698).
- `PUT   /treatment-plans/{id}/items/reorder`
- `POST  /treatment-plans/{id}/items/{item_id}/complete`
- `POST  /treatment-plans/{id}/confirm`     — `plans.confirm`; draft → pending
- `POST  /treatment-plans/{id}/reopen`      — pending → draft, cancels linked budget
- `POST  /treatment-plans/{id}/close`       — `plans.close`; any → closed; cancels a linked draft/sent budget (not an accepted one, #1333)
- `POST  /treatment-plans/{id}/reactivate`  — `plans.reactivate`; closed → draft
- `DELETE /treatment-plans/{id}`            — `plans.write`; draft, pending, active or closed plans. 409 while `deletion-preview` lists a blocker: `status` (completed/archived), `budget_accepted`, `booked` (live appointment on an item). Cancels a linked draft/sent quote like `close()` (#1565)
- `POST  /treatment-plans/{id}/contact-log` — record reception touchpoint
- `GET   /treatment-plans/pipeline`         — bandeja (5 tabs)
- `POST  /treatment-plans/{id}/link-budget` — attach an existing quote; refuses terminal quotes, a plan that already has a live quote, and a quote linked to another plan (400). No UI caller — the product path is confirm → generated quote (issue #177).

The DELETE query flag `remove_earned_entries` defaults to false. With
true, the server rechecks invoice links inside the deletion transaction.
An invoice line linked through `budget_item_id → budget_items.treatment_id`
protects every session of that treatment, even for a partial invoice or
a draft. The link cannot identify a particular instalment. Cancelled,
voided and soft-deleted invoices are excluded. Unlinked lines for this
patient generate a warning. The operator checks them before opting in.
Payments and allocations stay intact.

> **Notes endpoints moved.** Since issue #60 the `clinical_notes` module
> owns every clinical-note CRUD path (`/api/v1/clinical_notes/*`). The
> per-item completion endpoint here no longer accepts `note_body` — the
> client orchestrates a follow-up POST to `clinical_notes` when the
> dentist captures a note at completion time.

## Dependencies

`manifest.depends = ["patients", "agenda", "odontogram", "catalog", "budget", "media", "billing"]`.
Seven dependencies. Billing reads the ledger through its payments dependency.
Imports and foreign keys require a declared dependency.

## Permissions

`treatment_plan.plans.{read,write,confirm,close,reactivate}`.
Clinical-note permissions live in the `clinical_notes` module since
issue #60.

`PlanDetailView.vue` gates each action on the permission of the route
it calls (#1270): `plans.write` for item edits, reorder, doctor chip,
reopen and budget generation; `plans.confirm`, `plans.close` and
`plans.reactivate` for those transitions; chart planning also needs
`odontogram.treatments.write`. Its `readonly` prop only forces a fully
read-only view — callers must not derive it from another module's
permission (the patient file used to pass `!odontogram.write`).

The draft card in the patient file's plans list
(`TreatmentPlanMiniCard.vue`) offers the same Confirm (`ConfirmPlanModal`
→ `POST /confirm`), shown only with `plans.confirm` (#1332). There is no
"Activate" action: `PATCH /status` only completes (every item finished) or
archives a plan; each other transition has its own endpoint or comes from
the quote acceptance (`DEDICATED_PLAN_TRANSITIONS`).

## Events emitted

| Event | When | Notes |
|---|---|---|
| `treatment_plan.plan_deleted` | plan soft-deleted | Transactional. Payload `{clinic_id, patient_id, plan_id, remove_earned_entries, sessions: [{session_id, treatment_id}]}`. Payments receives only eligible completed session pairs, or an empty list for the default choice. |
| `treatment_plan.created` | plan created | consumed by `patient_timeline` |
| `treatment_plan.status_changed` | status transition | currently no subscribers |
| `treatment_plan.confirmed` | draft → pending | snapshot payload (items, totals, patient). Subscriber: `patient_timeline`. |
| `treatment_plan.closed` | any → closed | payload includes `closure_reason`. Subscriber: `patient_timeline`. |
| `treatment_plan.reactivated` | closed → draft | Subscriber: `patient_timeline`. |
| `treatment_plan.treatment_added` | item added | snapshot payload (catalog_item_id, tooth, surfaces, unit_price, budget_id, user_id). Subscriber: `budget`. |
| `treatment_plan.treatment_removed` | item removed | payload includes `budget_id`, `user_id`. Subscriber: `budget`. |
| `treatment_plan.treatment_completed` | item marked done | consumed by `patient_timeline`, `recalls`. Payload includes `treatment_category_key` (snapshot, may be null) so subscribers can map a completed treatment to a follow-up policy without importing catalog or treatment_plan models (issue #62). Earned-ledger generation **moved out** of this event since the multi-session feature — see `item_session_completed` below. |
| `treatment_plan.item_session_completed` | one session of a multi-session item marked done | payload: `{plan_id, item_id, session_id, sequence, label, amount, treatment_id, patient_id, completed_by, recorded_by, performed_by, occurred_at}` (`performed_by` = chosen/default performer, #1606). Consumed by `payments` (earned entry, idempotent on `(treatment_id, session_id)`). Fires for every completed session — single-session items publish it once on completion. |
| `treatment_plan.budget_sync_requested` | manual resync | snapshot payload includes full `items[]`, `user_id`. Subscriber: `budget`. |
| `treatment_plan.item_completed_without_note` | completion check | consumed by `patient_timeline` |

Clinical-note created events (`clinical_notes.{administrative,diagnosis,treatment,plan}_created`) live in the `clinical_notes` module.

> All events above are declared in `EventType` and published via the
> constants. ``items_reordered`` used to be a string-only literal —
> it now lives at `EventType.TREATMENT_PLAN_ITEMS_REORDERED`.

## Events consumed

| Event | Handler | Effect |
|---|---|---|
| `appointment.completed`         | `on_appointment_completed`  | for each linked item ticked `completed_in_appointment`: active plan → `complete_item` (next pending session → `item_session_completed`, finalizes on the last one, #1185); otherwise marks the item completed directly (ungated) |
| `budget.accepted`               | `on_budget_accepted`        | pending → active; also closed(rejected_by_patient) → active on a resent version (idempotent). Reprices pending sessions from the payload's `items[].net_amount` (issue #167) — also on an already active plan, whose regenerated quote was accepted after the first was cancelled (#1337) — then runs the completion check: a plan whose items were all performed before the acceptance ends `completed` (#1335) |
| `budget.rejected`               | `on_budget_rejected`        | pending → closed (closure_reason=rejected_by_patient) |
| `budget.renegotiated`           | `on_budget_renegotiated`    | pending → draft via `reopen_from_budget` (never writes the budget row) |
| `budget.cancelled`              | `on_budget_cancelled`       | pending → draft via `reopen_from_budget`; no-op without `plan_id` |
| `budget.superseded`             | `on_budget_superseded`      | repoint `budget_id` to the resent version (only while still pointing at the old one) |
| `odontogram.treatment.surfaces_changed` | `on_treatment_surfaces_changed` | classic-chart surface edit of a planned treatment: 409 on a locked plan; otherwise reprice pending sessions and replace the draft quote line via `treatment_removed` + `treatment_added` (#1951) |
| `odontogram.treatment.performed` | `on_treatment_performed`   | mark planned item completed when its tooth treatment is performed |

## Agenda planned-work provider

``agenda_provider.py`` implements agenda's ``PlannedWorkProvider``
protocol (registered in ``on_activate()`` — ADR 0020, issues #309/#325/#337):
the full ``Appointment.treatments`` eager-load options, the
booking-time validation rules (draft/pending/active plans bookable —
#108 — items only while ``pending``), creation of the link rows with
their catalog snapshot, and the clinic-scoped row lookup for agenda's
visit-note editor. Since #337 this module also OWNS
``AppointmentTreatment`` (``appointment_treatments``): the
planned-item FK is NOT NULL, so the table is the plan's visit bridge;
its ``appointment`` relationship installs ``Appointment.treatments``
by backref. The table was created by agenda's ag_0001 and needs no
migration — future ALTERs live on the ``tp`` Alembic branch.

## Frontend slots consumed

| Slot (host) | Component | Purpose |
|---|---|---|
| `patient.diagnosis.view` (patients) | `clinical/UnifiedOdontogramView.vue` | optional replacement for Diagnosis mode when `unified_odontogram_enabled` is on (`id: treatment_plan.patient.diagnosis.view`) |
| `patient.summary.cards` (patients) | `summary/PlanCard.vue` | active-plan smart card |
| `budget.new.form` (budget) | `budget/NewBudgetPlanHint.vue` | "this patient has plan X without a quote — generate it from the plan" (issue #177) |

## Lifecycle

- `removable=False`. Plans tie patients ↔ budgets ↔ tooth treatments;
  removing the module would orphan all three.

## Gotchas

- **Both searches match term by term** (#1038) on number, title and
  patient name, so "Juan Pérez" works. The plan list folds patient names and titles.
- **The pipeline skips archived patients** (#1646): it is reception's call
  list, so `list_pipeline` filters `pat.status <> 'archived'` in the shared
  WHERE (rows and total). `list` (the plan search) still shows them.
  `do_not_contact` patients stay listed (the tabs are also an internal work
  list) with a badge and without the Call / WhatsApp actions.
- **Reactivation undoes closing on the chart** (#1034): closing soft-deletes
  the plan's planned treatments in the transaction that stamps `closed_at`,
  and both revive paths restore those. Any new way into `closed` must stamp
  `closed_at` before the cleanup.

- **Plan → budget direct call is the carve-out.** `confirm()` calls
  `BudgetService.create_from_plan_snapshot` synchronously to keep the
  draft-budget creation transactional with the state transition.
  Allowed because `budget` is in `manifest.depends`. Item-level
  add/remove sync remains event-driven (the snapshot payloads carry
  enough data so `budget` doesn't import treatment_plan).
- **`confirm()` relinks `budget_id` whenever the provisioned budget
  differs.** A reactivated or renegotiated plan still points at its
  terminal budget; the idempotency check in
  `BudgetService.create_from_plan_snapshot` treats
  cancelled/rejected/expired as terminal and provisions a fresh draft
  (issue #162). Don't revert the link condition to `budget_id is None`.
- **A plan is locked only while its budget is `sent`/`accepted`.**
  Terminal budgets (cancelled/rejected/expired) are dead paper and do
  not freeze the plan. The lock also covers session edits, adds and
  deletes (`_ensure_unlocked`), because sessions carry the booked money
  (#867). Completing or cancelling a session stays ungated. Mirrored in `PlanDetailView.vue` and
  keep the two predicates in sync. (`TreatmentPlanDetail.vue` was
  dead code and was removed in #167.)
- **Every handler in `events.py` is transactional** (ADR 0019, issue
  #183): it declares `db` and runs inside the publisher's session, so
  plan and budget move together or not at all. A handler that publishes
  forwards `db=db`.
- **Budget-side reopens go through `reopen_from_budget`,** which never
  writes the budget row — the publisher is already cancelling it, and
  `reopen()` would cancel it again and echo `budget.cancelled` straight
  back into this module. `reopen()` itself cancels the linked budget with
  `publish_event=False` for the symmetric reason. (Both used to be about
  lock avoidance; sharing the publisher's session removed that half.)
  `close()` does the same for a quote still in `draft`/`sent` (#1333),
  so a withdrawn plan's quote cannot be signed; it never cancels an
  `accepted` quote. `delete()` does the same for a draft plan that got
  a quote through `generate-budget` / `link-budget`, and refuses any
  non-draft plan with `PlanNotDeletableError` → 409 (#1565). Unlike
  `close()` it also refuses a draft whose quote is `accepted` (a
  reactivated plan): the plan disappears, so the signed quote would be
  orphaned.
- **The plan owns the lines of its linked quote (issue #176).** The
  budget module answers 409 to manual add/remove on a plan-linked quote;
  the only way a line reaches that quote is through this module's
  `treatment_added` / `treatment_removed` events. Don't add a reverse
  (quote → plan) mirror — a `PlannedTreatmentItem` needs an odontogram
  `Treatment`, and the double write was judged not worth it.
- **Plan ↔ budget item sync goes through events**, not direct calls.
  Adding a treatment to a plan publishes
  `treatment_plan.treatment_added` with a denormalized snapshot
  (catalog_item_id, tooth, surfaces, unit_price, budget_id); the
  budget module's handler creates the matching budget line.
- **Item completion has two paths**: the user marks an item complete
  here, or the odontogram fires `odontogram.treatment.performed`. Both
  must converge to the same state — keep them idempotent.
- **Sessions are the source of earned signal.** Every plan item now
  owns ≥1 `PlannedTreatmentItemSession` (backfilled by `tp_0006`).
  Per-session completion fires `item_session_completed`; the item
  finalizes (and `treatment_completed` fires) only when every session
  is in a terminal state and at least one is `completed`. Editing a
  completed session is refused — its amount is the snapshot that
  payments already booked.
- **Completing a session/item requires the plan to be `active`.**
  `complete_session` (and the `complete_item` shim) raise `ValueError`
  → 400 otherwise, and `PlanTreatmentList` hides the action until then.
  Money is booked on completion and sessions are repriced to the
  accepted quote only at acceptance, so completing earlier would book
  catalog prices (issue #167). The odontogram-first
  (`on_treatment_performed`) and appointment paths are deliberately
  **not** gated — they record a clinical fact that already happened.
  Since #1185 the appointment path sends items of an **active** plan
  through `complete_item` (one session per visit), so revenue and the
  chart follow; items of a non-active plan keep the old ungated
  fact-recording (status flip only — no session, revenue or chart).
- **Cancelling every session cancels the whole item.** The item becomes
  terminal `cancelled`, its unused planned odontogram treatment is
  cleaned up through `_cleanup_orphan_planned_treatments`, and no earned
  payment is created. An active plan auto-completes when every item is
  completed or cancelled. Cancelling the last pending session on a
  non-active plan is rejected with 409; the client asks for confirmation
  before cancelling the last pending session. Accepted quotes stay unchanged.
- **Sessions are repriced at acceptance, pending ones only.**
  `_reprice_sessions` scales an item's pending sessions so that
  Σ(all sessions) == the accepted line's `net_amount` (ex-tax, line +
  prorated global discount), matched by `treatment_id`. Completed
  sessions keep their amount (payments already booked it); cancelled
  ones are inert. Cent drift lands on the last pending session.
  `generate-budget` leaves completed items out of the new quote, so a
  quote regenerated on an active plan never bills finished work twice
  (#1337).
- **A cancelled item is never quoted again (#1507).** `generate-budget`,
  the `confirm()` snapshot (`_build_plan_snapshot`, also its
  `total_estimated`) and `request_budget_sync` all skip items in
  `cancelled`. A new reader that builds quote lines from plan items
  must do the same.
- **A treatment's price is booked exactly once** — by sessions or by
  the odontogram, never both. Finalization calls
  `TreatmentService.perform(publish_price=False)` so the performed
  event carries `unit_price: null` (sessions already booked the money);
  conversely, `on_treatment_performed` (odontogram-first) cancels the
  item's pending sessions so they can't book on top of the row payments
  just wrote. Breaking either side double-charges the patient. That row
  books the accepted quote line's amount (payments reads the `accepted`
  budget, #1334), i.e. what the cancelled sessions carried, not the
  catalog `unit_price` the event holds.
- **Completion still emits an audit event.** `treatment_plan.item_completed_without_note`
  fires whenever an item is completed; the timeline reconciles it with a
  follow-up `clinical_notes.treatment_created` event when the client
  captured a note. Don't bypass — the event is the only signal that an
  item was completed at all.
- **Don't import `clinical_notes`.** The dependency is one-way:
  `clinical_notes → treatment_plan`. The frontend calls both modules
  during completion; do not add a server-side cross-module import.
- **Auto-close cron lives here** (`tasks.py:auto_close_expired_plans`),
  not in budget — closing a plan is a treatment_plan write and budget
  is in this module's depends, so the read of `budgets` from the
  cron query is allowed.
- **The cron reads each clinic's config inside that clinic's `try`.**
  `plan_auto_close_days_after_expiry` and the timezone are read in
  `_close_for_clinic`, through `core.utils.clinic_settings.read_budget_days_setting`
  (bad value -> 30-day default + warning). Reading them with `int(...)` in
  the loop that builds the tasks let one stored `null` stop the job for
  every clinic (#1276).

## Related ADRs

- `docs/adr/0001-modular-plugin-architecture.md`
- `docs/adr/0003-event-bus-over-direct-imports.md`
- `docs/adr/0006-budget-public-link-2-factor-auth.md`

## CHANGELOG

See `./CHANGELOG.md`.
