---
module: treatment_plan
last_verified_commit: 3da239a6
---

# Treatment Plan — events

Per-module slice of [`docs/events-catalog.md`](../../events-catalog.md)
(auto-generated). Update both files when adding or removing events.

## Published

| Event | When | Payload |
|-------|------|---------|
| `treatment_plan.plan_deleted` | Plan soft-deleted | Transactional (`db=db`). Payload `{clinic_id, patient_id, plan_id, remove_earned_entries, sessions: [{session_id, treatment_id}]}`. The server rechecks invoice links and sends only eligible completed pairs on opt-in. The default sends an empty list. Subscriber: `payments`. |
| `treatment_plan.created` | Plan created | Consumed by `patient_timeline`. |
| `treatment_plan.status_changed` | Status transition | Currently no subscribers. |
| `treatment_plan.confirmed` | draft → pending | Snapshot payload (items, totals, patient). Subscriber: `patient_timeline`. |
| `treatment_plan.closed` | any → closed | Includes `closure_reason`. Subscriber: `patient_timeline`. |
| `treatment_plan.reactivated` | closed → draft | Subscriber: `patient_timeline`. |
| `treatment_plan.treatment_added` | A `PlannedTreatmentItem` is added to a plan via `POST /treatment-plans/{id}/items`. | `plan_id`, `item_id`, `treatment_id`, `clinic_id`, `patient_id`, `budget_id` (nullable), `catalog_item_id` (nullable), `tooth_number` (nullable), `surfaces` (nullable), `unit_price` (nullable, decimal-as-string), `assigned_professional_id` (nullable, snapshot of the doctor responsible for this line), `user_id` (acting user, nullable). |
| `treatment_plan.treatment_removed` | Item removed | Includes `budget_id`, `user_id` (acting user). Subscriber: `budget`. |
| `treatment_plan.items_reordered` | `reorder_items` — `PUT /treatment-plans/{id}/items/reorder`. | `clinic_id`, `plan_id`, `item_ids` (new order) | — |
| `treatment_plan.treatment_completed` | Item finalized (all sessions terminal, ≥1 completed) | Audit/recall path only — carries **no price**; earned-ledger generation moved to `item_session_completed` with the multi-session feature. Subscribers: `patient_timeline`, `recalls`. |
| `treatment_plan.item_session_completed` | One session of a plan item marked done (single-session items publish it once on completion) | `plan_id`, `item_id`, `session_id`, `sequence`, `label`, `amount`, `treatment_id`, `patient_id`, `completed_by`, `recorded_by`, `performed_by` (chosen/default performer, #1606; payments attributes the earned row to it), `occurred_at`. Consumed by `payments` (earned row, idempotent on `(treatment_id, session_id)`). |
| `treatment_plan.budget_sync_requested` | Manual resync | Snapshot payload includes full `items[]`, `user_id` (acting user, nullable). Subscriber: `budget`. |
| `treatment_plan.item_completed_without_note` | Completion check | Consumed by `patient_timeline`. |

**No double booking.** When the last session finalizes the item, the
service calls `TreatmentService.perform(publish_price=False)` so the
resulting `odontogram.treatment.performed` carries `unit_price: null`
— the sessions already booked the money in the payments earned ledger.

## Subscribed

Every handler is **transactional** (ADR 0019): it declares `db` and runs in
the publisher's session, so plan and budget move together or not at all
(issue #183).

| Event | Handler | Effect |
|-------|---------|--------|
| `appointment.completed` | `events.py::on_appointment_completed` | For each linked item ticked `completed_in_appointment`: on an `active` plan, complete its next pending session through `complete_item` (publishes `item_session_completed`, so payments books the revenue; the last session finalizes the item and performs the odontogram treatment — issue #1185). On any other plan status the item is marked completed directly, ungated, without sessions, revenue or chart. |
| `budget.accepted` | `events.py::on_budget_accepted` | pending → active; also closed(`rejected_by_patient`) → active when the patient accepts a resent version (issue #162). On either transition the item's **pending** sessions are rescaled to the payload's `items[].net_amount` (matched by `treatment_id`) so the earned ledger books the discounted price the patient signed (issue #167). After the repricing the plan goes through the same completion check as an item completion: if every item was already performed (the odontogram and appointment paths are not gated on a pending plan) it moves on to `completed` and publishes a second `treatment_plan.status_changed` (active → completed) (#1335). An already-active plan keeps its status but its pending sessions are repriced the same way, so a quote regenerated after the accepted one was cancelled reaches the plan (issue #1337); repricing the same quote twice is a no-op. |
| `budget.rejected` | `events.py::on_budget_rejected` | pending → closed (`closure_reason=rejected_by_patient`). |
| `budget.renegotiated` | `events.py::on_budget_renegotiated` | pending → draft via `reopen_from_budget` (never writes the budget row — the publisher is already cancelling it, and an echoed `budget.cancelled` would loop back here). |
| `budget.cancelled` | `events.py::on_budget_cancelled` | pending → draft via `reopen_from_budget` (issue #162). No-op without `plan_id` (standalone budget). |
| `budget.superseded` | `events.py::on_budget_superseded` | Repoint `plan.budget_id` to the resent version — only while the plan still points at the superseded budget (idempotent). Status untouched. |
| `odontogram.treatment.surfaces_changed` | `events.py::on_treatment_surfaces_changed` | A classic-chart surface edit on a `planned` treatment that is on a plan (#1951); performed treatments don't publish it. A locked plan (`_is_plan_locked`) refuses it with 409 `Plan is locked by an active budget`, which rolls the chart edit back. Otherwise the item's pending sessions are rescaled to the new `price_snapshot` (completed ones kept, as in `_reprice_sessions`) and, with a linked quote, `treatment_plan.treatment_removed` + `treatment_plan.treatment_added` replace its line (budget only acts on a draft). A treatment on no plan is left alone. |
| `odontogram.treatment.performed` | `events.py::on_treatment_performed` | Mark the matching pending item completed **and cancel its pending sessions** (no session events) — the performed event already carried the full price to payments; a later session completion would book the same money twice. |

## Adding a new event

1. Add the constant to `backend/app/core/events/types.py` (`EventType`).
2. Publish from a service method after `flush()` — the bus runs handlers
   inline, *before* the request commits. Pass `db=db` so transactional
   subscribers can join the transaction (ADR 0019, issue #183).
3. Add the row to the table(s) above.
4. Run `python backend/scripts/generate_catalogs.py` to refresh the
   global catalog.
