# Budget module

The budget list uses `fold_contains` for patient names and escaped `icontains` for budget numbers.

Dental treatment quotes, versioning, signatures, PDF.

## Document delivery (#1714)

POST `/budgets/{id}/send` also accepts `sent`. It appends one `sent` history entry, which resets the reminder reference date, and publishes the usual `budget.sent` payload. Only the initial send records `status_changed`. Keep terminal-version cloning on `/resend`. The detail viewer uses the audited preview route for drafts and the unsigned download route otherwise.

## Public API

Routes mounted at `/api/v1/budget/`. Authenticated subset:

- CRUD + version + signature workflow (legacy).
- `POST /budgets/{id}/{renegotiate,accept-in-clinic,resend,
  send-reminder,set-public-code,unlock-public}` (workflow rework).
  `/resend` only accepts terminal budgets (rejected/expired/cancelled)
  and republishes the plan link via `budget.superseded`.
- `GET  /budgets/{id}/pdf` — unsigned PDF.
- `GET  /budgets/{id}/pdf/signed` — signed PDF (404 if not signed).
- `GET  /budgets/{id}/signature` — signature metadata (no raw PNG).

Public subset (no staff auth, 2-factor verification — ADR 0006) under
`/api/v1/budget/public/budgets/{token}/`:

- `GET    /meta`
- `POST   /verify`           (rate-limited; sets HttpOnly cookie)
- `GET    /`                 (cookie-protected; idempotent viewed_at)
- `POST   /accept`           (cookie-protected)
- `POST   /reject`           (cookie-protected)
- `GET    /pdf/signed`       (cookie-protected; 404 until accepted;
                              10/min per token; audit via
                              `BudgetAccessLog`)

## Dependencies

`manifest.depends = ["patients", "catalog", "odontogram"]`.

## Permissions

`budget.read`, `budget.write`, `budget.admin`,
`budget.renegotiate`, `budget.accept_in_clinic`.

## Tools exposed

Agent tools in `tools.py` (wrap `BudgetService` / `BudgetWorkflowService`).

| Tool | Category | Wraps | Permission |
|---|---|---|---|
| `list_budgets` | READ | `BudgetService.list_budgets` | `budget.read` |
| `get_budget` | READ | `BudgetService.get_budget` | `budget.read` |
| `send_budget` | DESTRUCTIVE | `BudgetWorkflowService.send_budget` | `budget.write` |

`send_budget` is DESTRUCTIVE because emailing the patient is an
irreversible external side effect. Amounts here are the budget axis
only — never combined with payments data.

## Events emitted

- `budget.sent` (payload includes `sent_by`, the staff user).
- `budget.accepted` (snapshot payload includes `accepted_by` — the
  staff user, `null` when the patient accepts on the public link so
  activity_journal records no actor (#1420) — `accepted_via`,
  `plan_id`, and `items[]` with per-line `net_amount` — ex-tax, after
  line + prorated global discount — so `treatment_plan` can reprice
  sessions without reading budget rows; issue #167).
- `budget.rejected` (snapshot payload with `rejection_reason`,
  `plan_id`, `rejected_by` — the staff user, `null` when the patient
  rejects on the public link).
- `budget.expired` (snapshot payload with `days_overdue`, `plan_id`).
- `budget.renegotiated` (snapshot payload with `plan_id`).
- `budget.cancelled` (direct staff cancel; payload with `plan_id`,
  `reason`. Suppressed with `publish_event=False` when the cancel is
  initiated by `treatment_plan.reopen()` — see gotchas).
- `budget.superseded` (resend cloned a terminal budget to a new draft
  version; payload with old `budget_id`, `new_budget_id`, `plan_id`.
  Published **after** commit — see gotchas).
- `budget.viewed` (idempotent first-open, snapshot payload).
- `budget.reminder_sent` (snapshot payload with `milestone_days` and
  `automatic`). The `send_budget_reminders` cron fires once at 7 and once
  at 14 clinic days after the latest `sent` history entry (not
  `valid_from`); a milestone is done once `last_reminder_sent_at` falls on
  or after its day, and only the latest milestone reached is sent (#1115).

## Events consumed

- `treatment_plan.treatment_added` / `treatment_plan.treatment_removed`
  / `treatment_plan.budget_sync_requested` — sync with treatment_plan
  via **snapshot payloads only** (no cross-module ORM imports).
- `odontogram.treatment.performed` — mark line items done when the
  underlying tooth treatment is performed.

## Frontend acceptance

The budget detail page owns its inline accept/reject form. The shared
`SignatureCanvas` remains in use by the public budget signing page.

## Frontend slots exposed

| Slot | Ctx | Consumer |
|---|---|---|
| `budget.new.form` | `{ patient }` | `treatment_plan` registers `NewBudgetPlanHint` (patient has a draft/pending plan without a quote → go generate it from the plan, issue #177). |
| `budget.detail.sidebar` | `{ budget }` | `payments` registers `BudgetPaymentsCard` (cobrado vs pendiente, "Cobrar" action). Other modules may add follow-up reminders, signature blocks, etc. |

Budget never imports its slot consumers — the registry is the only
contract.

## Lifecycle

- `removable=False`. Billing depends on accepted budgets.

## Gotchas

- **A budget line has no `description` of its own.** The human-readable
  name comes from `BudgetItem.catalog_item.names` (JSONB), resolved with
  `app.core.i18n_names.catalog_name()` — the shared priority order, not a
  locale picked at the call site. `get_budget(include_items=True)`
  joinedloads `catalog_item`, so reading it does not lazy-load inside the
  async session. The `budget.get_budget` tool read a non-existent
  `item.description` for months because its test used an empty budget.

- **One version allocator: `BudgetService.next_version`.**
  `uq_budget_clinic_number_version` covers
  `(clinic_id, budget_number, version)`, so a new version must come from
  `max(version)` over the budget number — never from the version of the
  row being cloned. `clone_to_new_draft` (resend) used
  `budget.version + 1` while `duplicate_budget` used `max + 1`, so
  resending a terminal version twice, or resending an old terminal
  version after a newer one existed, hit the constraint and 500'd with
  the INSERT in the response body. Both paths go through `next_version`
  now; the resend route also maps a losing concurrent insert to 409.
  Resending the same terminal version more than once is allowed by
  product decision (2026-10-16): each resend becomes a new draft version,
  and the plan link follows the last `budget.superseded`. Don't add a
  "newer version exists" 409.

- **Resend and duplicate restart the validity window.**
  `workflow.fresh_valid_until` gives the new draft today +
  `budget_expiry_days` (the rule `create_from_plan_snapshot` uses), in-date
  source or not; a source with no `valid_until` keeps none. Copying the
  source's date made a resent expired quote expire again overnight
  (#1113).

- **Read `budget_expiry_days` through `read_budget_days_setting`.**
  `clinic.settings` is free JSON; `core.utils.clinic_settings` falls back
  to the default (with a warning) for a stored `null`, string or
  out-of-range value. A bare `int(...)` 500'd quote creation and resend
  on a stored `null` (#1276). The settings PATCH (core) rejects `null` and
  values outside 7-180 with 422.

- **GDPR erasure clears the send-history email, retains the signer's.**
  `erasure.BudgetErasureContributor` owns the `budget` coverage scope
  (ADR 0038, #657). When `email` is erased it sets `recipient_email` to
  `null` in the patient's `budget_history` states (written by
  `send_budget`, returned by `GET /budgets/{id}/history`) and leaves
  `BudgetSignature.signed_by_email`: blanking that would cut the signature
  loose from its `document_hash`, which is what makes the acceptance
  provable (Art. 17(3)(e)). Status is `retained` if a signed quote keeps a
  signer email, else `erased` (#1830). It acts only on `email` — there is
  no phone or national-id column here — so a phone- or identity-only run
  reports `not_applicable`. A new history key or column holding patient
  contact must be cleared there too.

- **Budget → treatment_plan is event-driven, never direct.** Don't
  import treatment_plan services or models from here. The reverse
  direction (treatment_plan → budget) is allowed because budget is in
  treatment_plan's depends. See ADR 0003.
- **Snapshot-only event handlers.** `_on_treatment_added_to_plan` and
  friends consume the data carried in the payload (catalog_item_id,
  tooth, surfaces, unit_price, budget_id) — no fetches against the
  publisher's tables. They are transactional (ADR 0019, issue #183): the
  quote mirrors the plan inside the publisher's transaction, so a failed
  mirror fails the request instead of silently dropping a line.
- **Plan reverse-lookup uses raw SQL** — `service.lookup_linked_plan`
  is the single implementation (workflow's `_lookup_plan*`, the detail
  endpoint and billing's invoice detail all go through it) instead of
  importing the `TreatmentPlan` model, so event payloads can carry
  `plan_id` without violating ADR 0003. It deliberately does NOT walk
  the `parent_budget_id` chain — a stale old version must resolve to no
  plan once the link moved on.
- **A plan-linked quote's lines belong to the plan (issue #176).**
  `add_item` / `remove_item` raise `PlanOwnsLinesError` (→ 409) when a
  plan references the budget; staff add/remove treatments on the plan
  and the `treatment_plan.treatment_{added,removed}` handlers mirror
  them. The handlers call `BudgetItemService` directly, so they are not
  gated. `update_item` (price, discount, VAT) stays open — negotiating a
  line is reception's job and the plan reprices at acceptance.
- **`budget.superseded` publishes before commit**, like every other
  event. It used to be the sole deviation: the treatment_plan handler
  points `treatment_plans.budget_id` (an FK) at the new budget row, which
  from its own session was invisible → FK violation the bus swallowed →
  relink silently lost. The handler is transactional now (ADR 0019,
  issue #183), so the row is visible and the workaround is gone.
- **`cancel_budget(publish_event=False)` is for plan-initiated
  cancels.** `treatment_plan.reopen()` cancels the budget inside its own
  transaction; an echoed `budget.cancelled` would send the plan through a
  reopen it is already performing. Direct staff cancels keep the default
  and publish. (Pre-#183 this was also a deadlock guard — the handler ran
  on its own session; it shares the publisher's now.)
- **`pricing.allocate_global_discount` is the only proration formula.**
  `_recalculate_totals` itself goes through it (issue #181): the global
  discount is prorated per line ex-tax and VAT is charged on the
  discounted base, so `total_discount`/`total_tax` on the quote equal
  the invoice's. Every per-line consumer (the `budget.accepted`
  payload, `BudgetDetailResponse.items[].{global_discount_share,
  net_line_total}`, `billing.create_from_budget`, the PDF) uses the same
  helper. Don't re-derive it — the invoice wizard and the plan sessions
  must land on the same cents. `net_line_total` (VAT-inclusive, after
  both discounts) is the figure every price surface shows; `line_total`
  is the pre-global gross, shown struck through only when the global
  share lowers it (`net_line_total < line_total`), on the screens and
  the PDF alike.
- **The add-item modal previews with `utils/budgetLineAmounts.ts`**, a
  copy of `BudgetItemService._calculate_line_totals` (VAT of the item's
  VAT type, absolute discount capped at the line, cents half away from
  zero). Billing's `lineAmounts` does the same for invoices, but budget
  does not depend on billing, so change both with their services (#1235).
  The catalog search returns only `vat_type_id`; the modal resolves the
  rate from `/catalog/vat-types?include_inactive=true`.
- **Budget versioning** keeps every prior version — never overwrite.
- **The list's filters are defined once, in
  `BudgetService.list_filter_conditions`.** `list_budgets` and payments'
  `/filters/budgets-by-status` (the Cobro filter's id set, capped at 1000)
  both build their WHERE from it, and the `/budgets` page forwards every
  list filter to both calls. A new list filter goes into that helper and
  into the page's forwarded params, or it is applied only after the
  capped intersection and older matches go missing (#1487, #1542).
- **A percentage discount is capped at 100 (#1241).**
  `pricing.check_percentage_cap` is the one rule, used by billing too. The
  write schemas run it when type and value arrive together (422); the
  update services (`BudgetItemService.update_item`,
  `BudgetService.update_budget`) run it on the merged stored + sent pair,
  so a partial update can't switch an absolute 150 to a percentage (400).
  They check only when the request sends the discount type or value, so a
  row stored above 100 before the fix still takes other edits. The
  line/global calculations don't clamp a percentage, and such rows are not
  rewritten; `billing.create_from_budget` copies them as they are.
- **Public-link sessions are per-token** (cookie path scoped to
  `/api/v1/budget/public/budgets/{token}`) so a stolen cookie from one
  budget cannot unlock another.
- **`BUDGET_PUBLIC_SECRET_KEY`** signs the public session cookies and
  is independent from the global `SECRET_KEY`. Falls back in dev only.
- **Signed PDF tamper-evidence.** On accept, the workflow renders
  the signed PDF and stores its SHA-256 on
  ``BudgetSignature.document_hash``. The same hash is shown to
  staff and is what binds the signature to that exact PDF. Don't
  bypass this on new acceptance paths.
- **Public signed-PDF download** uses the same per-token cookie as
  the rest of the public flow — never expose the signed PDF on a
  cookie-less route. Audit rows go to ``BudgetAccessLog`` with
  ``success=True`` so they don't contribute to the lockout
  counter.
- ``budget.completed`` no longer exists. The transition
  ``accepted → completed`` and the manual "Mark completed" button
  were removed in 2026-04: ``completed`` was a bookkeeping flag
  with no auto-trigger and no real consumer. Use invoice paid /
  fully invoiced as the financial-closure signal instead.

## Related ADRs

- `docs/adr/0001-modular-plugin-architecture.md`
- `docs/adr/0003-event-bus-over-direct-imports.md`
- `docs/adr/0006-budget-public-link-2-factor-auth.md`

## CHANGELOG

See `./CHANGELOG.md`.
