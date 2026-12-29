---
module: treatment_plan
screen: detail
route: /treatment-plans/[id]
related_endpoints:
  - DELETE /api/v1/treatment_plan/treatment-plans/{plan_id}
  - DELETE /api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}
  - GET /api/v1/treatment_plan/treatment-plans
  - GET /api/v1/treatment_plan/treatment-plans/patient/{patient_id}
  - GET /api/v1/treatment_plan/treatment-plans/patient/{patient_id}/unplanned-treatments
  - GET /api/v1/treatment_plan/treatment-plans/pipeline
  - GET /api/v1/treatment_plan/treatment-plans/{plan_id}
  - PATCH /api/v1/treatment_plan/treatment-plans/{plan_id}/items/reorder
  - PATCH /api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/complete
  - PATCH /api/v1/treatment_plan/treatment-plans/{plan_id}/status
  - POST /api/v1/treatment_plan/treatment-plans
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/close
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/confirm
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/contact-log
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/generate-budget
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/items
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/items/bulk
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/link-budget
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/reactivate
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/reopen
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/sync-budget
  - PUT /api/v1/treatment_plan/treatment-plans/{plan_id}
  - PUT /api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}
  - PUT /api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/installments
related_permissions:
  - treatment_plan.plans.read
  - treatment_plan.plans.write
  - treatment_plan.plans.confirm
  - treatment_plan.plans.close
  - treatment_plan.plans.reactivate
related_paths:
  - backend/app/modules/treatment_plan/frontend/pages/treatment-plans/[id].vue
  - backend/app/modules/treatment_plan/router.py
last_verified_commit: 3da239a6
---

# Treatment plan detail

Plan view: header with patient, professional, and status; main
column with the items (catalog or odontogram tooth treatment); and
sidebar with the linked budget, executions, and contacts. This is
where you confirm, sync with the budget, mark items as performed,
and close or reactivate.

## At a glance

- **Status chip.** The header chip reflects the state: `draft`,
  `pending`, `active`, `completed`, `closed`. Actions change with
  the state.
- **Items** — add, reorder, complete. Each item references a
  catalog item and, optionally, an odontogram tooth treatment.
  Completing an item publishes
  `treatment_plan.treatment_completed` (with
  `treatment_category_key` for recalls).
- **Doctor per treatment.** Every item carries its own
  `assigned_professional_id`. New items inherit the plan's doctor.
  Click the coloured chip next to the item name to assign a
  different professional (e.g. filling by Dr A, endodontics by
  Dr B). When two or more doctors are involved in the plan, the
  chip colours make the mix visible at a glance. The chip stays
  editable while the item is pending, even after the plan is
  validated and the budget is active — reassignment is operational
  and does not change the patient-facing contract. Once an item is
  marked as completed, the chip becomes a read-only indicator and
  keeps showing `assigned_professional_id` (the clinician
  responsible for the treatment); completion can be triggered by
  reception or an admin on behalf of the clinician, so "who clicked
  Complete" is intentionally not the chart's reference.
- **Linked budget.** **Generate budget** / **Link to existing
  budget** / **Sync** buttons as needed. The plan publishes
  `treatment_plan.treatment_added / _removed /
  budget_sync_requested` so `budget` keeps the budget up to date.
- **Contacts** — front-desk touchpoint history. Useful when the
  plan is *pending* awaiting acceptance.
- **Clinical notes.** Can be attached to the plan from the
  `clinical_notes` module (slot `patient.detail.clinical.notes`).

## Adding treatments from the odontogram

The treatment bar under the odontogram shows the therapeutic
categories (Restorative, Surgery, Endodontics, Orthodontics) plus the
**Full mouth** tab:

- **Unplanned diagnoses strip (draft plans).** In an unlocked `draft`
  plan, users with `odontogram.treatments.write` see a collapsible
  **Unplanned diagnoses** strip above the item list whenever the patient
  still has diagnosed pathologies without a covering planned, active, or
  subsequently performed therapeutic treatment. Hovering a row highlights
  the tooth on the odontogram;
  clicking **Plan** creates the suggested (editable) therapeutic
  treatment inheriting tooth and surfaces and attaches it to the plan
  in one step. If attaching the item fails, the newly created planned
  treatment is rolled back automatically.
- **Per-tooth treatments** — select the treatment, then click the
  tooth (or teeth) on the odontogram.
- **Full mouth** — treatments with no tooth attached (first visit,
  dental cleaning, panoramic X-ray, whitening, dentures…), grouped by
  clinical category. Clicking one adds it straight to the plan without
  going through the odontogram. **Arch** items (splints,
  partial/complete dentures) ask for upper or lower arch first.
- With more than 12 global treatments a **search box** appears to
  filter by name.
- In the plan item list, full-mouth treatments show no tooth number;
  arch treatments indicate upper/lower.
- **Recurring fees with instalments** — only catalog items marked
  **Allows instalments** accept a **Number of instalments** (`2–120`)
  when added to an editable plan; it creates a single line priced
  `N × P` with `N` pending sessions of `P` labelled `1/N`, `2/N`, ….
  The field appears once, prefilled to `12` (with a live total preview
  for full-mouth and arch items). From an editable pending line of such
  an item, use **Change number of instalments** to add or remove
  trailing pending sessions without touching already completed sessions;
  reducing below the number of completed sessions is refused. Quotes
  generated or synced from the plan display the line as `N × P` using
  quantity `N`. Users allowed to change prices
  (`odontogram.treatments.price_override`) also see **Price per
  instalment**, prefilled with the catalog price; a different amount
  applies to every instalment (e.g. `12 × 80 = 960`) and flows to the
  sessions, the quote and the production booked on completion.

### If you already marked treatments as planned in Diagnosis

1. Open the patient's plan under **Clinical → Treatment plans**.
2. Choose **Add planned treatments from the odontogram**. The count shows
   how many treatments have no plan. The button appears only when there
   are eligible treatments and you can edit the plan.
3. Review the name, teeth or area and recorded price. All treatments start
   selected. Uncheck any you want to keep for another plan.
4. Click **Add**. An existing draft quote updates automatically. Otherwise
   you can quote the treatments from the plan.

If someone has already added one of the treatments, the whole batch is
cancelled. Review the refreshed list and select again.

## Confirm a plan

> Requires `treatment_plan.plans.confirm`.

1. On a `draft` plan, click **Confirm**.
2. `treatment_plan.confirmed` is published. The plan moves to
   `pending`.
3. If no budget was linked, **Generate budget** creates a new one
   on the `budget` module.

If an active plan's accepted budget is cancelled, **Generate budget**
creates a new one with only the items not yet done; cancelled items
are left out too. When the patient
accepts it, the remaining sessions take the new prices and discounts.

## Mark items as performed

> Requires `treatment_plan.plans.write`.

1. On the item, click **Mark as done**.
2. `treatment_plan.treatment_completed` is published. `recalls` can
   suggest a follow-up recall based on `treatment_category_key`.
3. To record a clinical note at that moment, use the *Add note*
   button (contributed by `clinical_notes`).

**Performed by.** The treatment is recorded as performed by the item's
assigned doctor (then the appointment's doctor, then you). To record a
different professional, mark the treatment from the odontogram edit
modal or from the appointment follow-up prompt, which both show a
**Performed by** selector. The history keeps who recorded it when that
is someone else.

## Multi-session treatments

Some catalog items (e.g. crown, root canal) carry a **session
template** with a label and price per step. When the treatment is
added to a plan, one session is created per step.

- The item header shows an **X/Y sessions** progress chip.
- Below the item, the session list renders one row per session (✓
  icon when completed, dashed circle when pending).
- Click the check on a pending session to mark it done — publishes
  `treatment_plan.item_session_completed`; `payments` records an
  "earned" entry for that amount.
- The item is finalized automatically when the last pending session
  is completed (the legacy completion flow runs at that point).
- **Sessions can only be completed once the plan is *In progress***
  (quote accepted). On draft/pending plans the check is hidden and the
  API answers 400 — nothing is charged before the patient signs.
- **Quote discounts flow to the sessions.** When the patient accepts a
  quote with a line or global discount, the pending sessions are
  rescaled to the discounted amount (ex-tax) and the item shows the
  catalog price ~~struck through~~ next to the effective price. What
  gets charged is what was signed.
- Cancel a session if it was not delivered — no earned entry is
  generated. If every session of an item is cancelled, the whole item
  becomes **Cancelled**, its unused planned odontogram treatment is
  removed, and no payment is earned. The plan completes automatically
  when all its items are completed or cancelled.
- A confirmation appears before cancelling an item's last pending
  session. On draft or pending plans, the API refuses this last-session
  cancellation (409); remove the item from the plan instead.
- If the treatment is marked performed from the **odontogram**, the
  full price is charged through that path and the item's pending
  sessions are cancelled automatically — the total is never charged
  twice.

## Change the plan's doctor

> Requires `treatment_plan.plans.write`.

1. Open **Edit plan** and pick a new professional.
2. If there are pending items still assigned to the previous
   doctor, a confirmation appears: *"Reassign pending treatments?"*.
3. Choose **Yes, reassign pending** to push all matching pending
   items onto the new doctor in the same save. Items with an
   explicit override (different doctor) and completed items are
   never touched.
4. Choose **No, keep as they are** to update only the plan-level
   doctor; the items stay where they were.

## Close or reactivate

> Closing requires `treatment_plan.plans.close`. Reactivating
> requires `treatment_plan.plans.reactivate`.

1. **Close** — pick reason: rejected, expired, cancelled,
   abandoned, or *other*. Publishes `treatment_plan.closed` with
   `closure_reason`. A quote that is still a draft or sent is
   cancelled with it, so the patient can no longer sign it; an
   accepted quote is left as it is.
2. **Reactivate** — back to `draft`. Publishes
   `treatment_plan.reactivated`. **Re-confirming** generates a fresh
   quote (the previously rejected/expired one becomes history and no
   longer locks the plan). Cancelled items are not quoted again.
3. **Automatic reactivation** — a plan closed as *rejected by the
   patient* returns to *In progress* on its own if the patient accepts
   a new version of the quote (*Resend* button on the quote).

## Permissions

| What you see / can do | Permission |
|-----------------------|------------|
| View detail, items, and contacts | `treatment_plan.plans.read` |
| Add/reorder items, complete them, log contacts | `treatment_plan.plans.write` |
| Confirm (draft → pending) | `treatment_plan.plans.confirm` |
| Close | `treatment_plan.plans.close` |
| Reactivate | `treatment_plan.plans.reactivate` |

A button your role cannot use is not shown, on this page and in the
patient file alike. A role without `treatment_plan.plans.write` sees
the plan read-only. Adding treatments from the odontogram also needs
`odontogram.treatments.write`.

## Troubleshooting

- **Confirmed the plan but no budget appears.** Confirming
  auto-creates the draft budget; reload the page. If the plan already
  had a live draft, it is reused instead of creating another.
- **The plan shows as locked.** Only *sent* or *accepted* budgets lock
  (they are a contract with the patient). A cancelled, rejected or
  expired budget does not lock: you can keep editing the plan.
- **I cancelled the quote from the budgets module.** The linked
  *pending* plan returns to *draft* on its own so you can edit and
  re-confirm it.
- **Patient accepted the budget but the plan is still pending.**
  Check that `budget.accepted` is flowing (the `budget` module must
  be installed and the budget actually accepted). The
  `on_budget_accepted` handler moves it to *active*.
- **Patient accepted the budget and the plan went straight to
  completed.** Every item was already done (performed on the
  odontogram or in an appointment) before the acceptance, so there
  was nothing left to do.
- **Cannot delete an item.** The item is already marked as done.
  Completed items remain as history.
- **Cannot complete an item.** Your role lacks
  `treatment_plan.plans.write` — or the plan is not *In progress* yet
  (the quote must be accepted first).
