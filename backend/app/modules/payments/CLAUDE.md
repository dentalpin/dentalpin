# Payments module

Patient-centric collections, allocations to budgets / on-account,
refunds, patient ledger, and dental payment reports.

Issue #53. ADR 0010 documents the architectural inversion: billing
depends on payments, the reverse is forbidden. The link
``invoice ↔ payment`` lives in the billing module's own
``invoice_payments`` table; payments does not import billing.

## Public API

Routes mounted at `/api/v1/payments/`.

| Path | Method | Permission |
|---|---|---|
| `/` | GET | `payments.record.read` |
| `/` | POST | `payments.record.write` |
| `/{id}` | GET | `payments.record.read` |
| `/{id}/reallocate` | POST | `payments.record.write` |
| `/{id}/refunds` | GET | `payments.record.read` |
| `/{id}/refunds` | POST | `payments.record.refund` |
| `/patients/{patient_id}/ledger` | GET | `payments.record.read` |
| `/patients/{patient_id}/pending-charges` | GET | `payments.record.read` |
| `/budgets/{budget_id}/allocations` | GET | `payments.record.read` |
| `/reports/summary` | GET | `payments.reports.read` |
| `/reports/trends` | GET | `payments.reports.read` |
| `/reports/by-method` | GET | `payments.reports.read` |
| `/reports/by-professional` | GET | `payments.reports.read` |
| `/reports/aging-receivables` | GET | `payments.reports.read` |
| `/reports/refunds` | GET | `payments.reports.read` |

`GET /reports/trends` lists every bucket from the one holding
`date_from` (Monday / 1st of month / 1 Jan) through `date_to`, empty
ones as zero, in the clinic's calendar days: `TrendAreaChart` and the
sparklines place points by index. A range over `MAX_TREND_BUCKETS`
(3660) buckets for its granularity answers 422.

`GET /` filters in SQL before pagination: `method` may repeat
(`?method=cash&method=card`, OR'd; a single value still works),
`search` is split on whitespace and every term must match the
patient's `first_name`, `last_name` or the `reference`, so "first last"
and "last first" both work (patient names use `fold_contains`, references use
`icontains(autoescape=True)`) (#1033, #1372).

The detailed [production report](../../../../docs/technical/reports/production-by-professional.md)
is served by `reports`, which can read strictly linked invoice status under
its existing billing dependency.

## Dependencies

`manifest.depends = ["patients", "budget"]`. **Never add billing** —
that would create a cycle (billing.depends includes payments). Read
ADR 0010 before touching the dependency list.

## Permissions

`payments.record.{read,write,refund}`, `payments.reports.read`.

Refund is admin/dentist by default. Clinic admins may grant
`payments.record.refund` to receptionists via the roles UI — no code
change required.

## Tools exposed

Agent tools in `tools.py` (wrap `PaymentReportsService`, no logic duplicated).

| Tool | Category | Wraps | Permission |
|---|---|---|---|
| `payments_summary` | READ | `PaymentReportsService.summary` | `payments.reports.read` |
| `collections_by_method` | READ | `PaymentReportsService.by_method` | `payments.reports.read` |
| `record_payment` | WRITE | `workflow.record_payment` | `payments.record.write` |
| `patient_payment_history` | READ | `LedgerService.get_patient_ledger` (filtered) | `payments.record.read` |

**Off-books boundary.** These expose the **collection axis only** (gross
collected / refunded). They drop `clinic_receivable_total` /
`patient_credit_total` — "what's owed" is the invoiced-minus-collected
diff this module must never surface (see the gotcha below). Aging /
ledger-**balance** tools are deliberately NOT exposed to the agent:
`patient_payment_history` strips the ledger down to payments + refunds
(+ on-account balance, which is a subset of what was paid) and drops
`total_earned` / `patient_credit` / `clinic_receivable` before
returning. Enforced by tests in `tests/test_module_tools.py`.

## Events emitted

- `payment.recorded` — payload `{clinic_id, payment_id, patient_id, amount, currency, method, payment_date, occurred_at}`.
- `payment.allocated` — payload `{clinic_id, payment_id, patient_id, actor_id, allocation_id, target_type, target_id, amount, previous_target_type, previous_target_id, context, occurred_at}`. Fired once per allocation row on create and on reallocate. **Published transactionally** (`db=db`, ADR 0019): billing's `payment_bridge` runs inside the same session and mirrors budget allocations onto the budget's invoices — a failure there rolls the payment back. `context` is an opaque dict echoed from `record_payment(context=...)`; this module never reads it.
- `payment.refunded` — payload `{clinic_id, payment_id, refund_id, amount, reason_code, refunded_by, occurred_at}`. **Published transactionally** (billing recomputes invoice status in-tx).

## Events consumed

| Event | Handler | Effect |
|---|---|---|
| `odontogram.treatment.performed` | `on_treatment_performed` | Upsert `PatientEarnedEntry` (single-session row, `source_session_id=NULL`) |
| `odontogram.treatment.deleted` | `on_treatment_deleted` | Delete the treatment's NULL-session row (#896). Session rows stay. |
| `odontogram.treatment.status_changed` | `on_treatment_status_changed` | Same, when `old_status` is `performed` and `new_status` isn't (#896). |
| `treatment_plan.plan_deleted` | `on_plan_deleted` | Transactional opt-in removal by clinic, patient and eligible session/treatment pair. The publisher checks invoice links. Payments and NULL-session rows stay. |
| `treatment_plan.item_session_completed` | `on_session_completed` | Upsert per-session `PatientEarnedEntry` keyed on `(treatment_id, source_session_id)`. Replaces the legacy `treatment_plan.treatment_completed` subscription since the multi-session feature — see ADR/changelog. |
| `budget.cancelled` | `on_budget_cancelled` | Transactional (ADR 0019): reallocate any payment allocations targeting the cancelled budget to `on_account` (`release_budget_allocations`, #2012). |
| `budget.rejected` | `on_budget_rejected` | Transactional (ADR 0019): same on budget rejection (falls back to `payment.recorded_by` when `rejected_by` is `null` on public-link reject, #2012). |
| `budget.expired` | `on_budget_expired` | Transactional (ADR 0019): same on budget expiry (#2012). |
| `budget.renegotiated` | `on_budget_renegotiated` | Transactional (ADR 0019): same when a budget is cancelled for renegotiation (#2012). |

Both handlers require `unit_price`/`price_snapshot` in the payload. If
the publisher omits it, the entry is skipped with a warning — see
gotchas below. **A null price is deliberate, not an error**: when
treatment_plan finalizes a sessioned item it publishes
`odontogram.treatment.performed` with `unit_price: null` because the
sessions already booked the money per-session. Exclusivity between the
two earned paths is the publishers' responsibility
(`docs/technical/payments/events.md`); this module stays a dumb ledger,
with one guard: the NULL-session row books `unit_price` **minus what the
treatment's session rows already booked**, and nothing when they cover it.
Performing a sessioned treatment on the odontogram after one of its
sessions was completed would otherwise count that session twice — the
event carries the full price, and treatment_plan only cancels the
*pending* sessions (#891). The price it starts from is the accepted
budget line's ex-tax amount (line + prorated global discount, the same
`net_amount` treatment_plan reprices the sessions to) when an `accepted`
budget has a line for the treatment, else the event's `unit_price`
(the catalog snapshot). Otherwise a discounted plan item performed on the
odontogram booked the undiscounted price (#1334).
Idempotency is DB-level: `uq_earned_treatment_session` (session rows) +
partial index `uq_earned_treatment_null_session` (NULL rows, `pay_0004`
— plain unique constraints treat NULLs as distinct).

**Professional attribution.** `PatientEarnedEntry.professional_id` (what
`/reports/by-professional` groups on) is the first of `performed_by`
(odontogram), `professional_id`, `completed_by` (treatment_plan session)
in the payload. Session rows booked before #1152 read only the first two
and keep `professional_id = NULL`; they are not backfilled.

## Frontend slots rendered

Entry points for payment-*gateway* modules (#365 / #263, ADR 0010).
`payments` registers nothing into them; on a clean install they render
nothing. Country gating is the gateway's `condition` (same as
`verifactu` / `india_gst`), never ours.

| Slot | Where | `ctx` |
|---|---|---|
| `payments.reports.actions` | Payments reports header | `{ from: string \| null, to: string \| null }` |
| `payments.collect.actions` | next to "New payment" (payments page), "Cobrar" (`PatientPaymentsPanel`, both buttons), "Collect" (`BudgetPaymentsCard`) | `{ patient?, budget?, prefer_invoice_id? }` — each host passes what it has |
| `payments.create.methods` | inside `PaymentCreateModal`'s own "Collect now" group, below the manual method chips (the group and its heading render only when `resolve()` returns an entry for the modal's ctx, #506) — the module component renders its own `.method-chip` buttons (the style is unscoped for that) and calls `ctx.select({ id, label, panel, panelProps? })`; on submit the modal validates patient/amount/allocations as usual and swaps its body for `panel` (props `form = { patient_id, patient_name, amount, allocations }` + `panelProps`), which emits `created(payment)` or `back`. Waiting/expiry/retries belong to the panel, never to the modal | `{ clinic, selectedId, select }` |
| `payments.list.row.meta` | payments list row, under the date · method line | `{ payment, clinic }` |
| `payments.ledger.row.meta` | patient ledger row, under the meta line | `{ entry }` |
| `payments.detail.sections` | payments list row, above the refund action (there is no dedicated detail view yet — this is its stand-in) | `{ payment }` |

## Frontend slots consumed

| Slot | Component | Permission |
|---|---|---|
| `budget.detail.sidebar` | `BudgetPaymentsCard` (cobrado / pendiente / allocations + "Cobrar" CTA) | `payments.record.read` |
| `reports.categories` | `PaymentsReportEntry` — **dormant**: the `/reports` dashboard stopped rendering this slot when it moved to native drill-down chips, and hardcodes the "Cobros" chip instead (`payments` is in its `manifest.depends`). The registration stays for backwards compatibility; see reports/CLAUDE.md. New entry points should target `reports.dashboard.widgets`. | `payments.reports.read` |
| `patient.detail.administracion.payments` | `PatientPaymentsPanel` (patient ledger inside the Administración tab — KPIs + timeline + row menu with refund / "Asignar a presupuesto…" (`PaymentReallocateModal` → `/reallocate`) + "Pendiente de cobrar" card) | `payments.record.read` |

Registered in `frontend/plugins/slots.client.ts`. Cards receive `ctx`
from the host page (`{ budget }`, `{ patient, patientId }`) and never
import anything from the host module's code — only the slot name and
the public endpoints.

## Lifecycle

- `installable=True`, `auto_install=True`, `removable=False`.
- Fiscal/contable retention forbids data deletion; uninstall is
  blocked by manifest.

## Gotchas

- **Methods are a closed list** — `PAYMENT_METHODS` (models) and the
  `PaymentMethod` Literal (schemas) must stay in sync; `upi` /
  `netbanking` (#365) exist for India gateway modules; the create modal
  and the list's method filter show them only when the clinic's
  server-side country is `IN` (`useClinicCountry`). The refund modal
  always offers the source payment's method, whatever the country.
- **`idempotency_key` short-circuits `record_payment`** (#365): a key
  hit returns the existing payment *before* any validation — the
  caller's retry gets the original row, allocations untouched. Unique
  per clinic via a partial index (`NOT NULL` only); `None`/empty never
  collides. Two *concurrent* calls both miss that pre-check — the INSERT
  runs in a savepoint and the `IntegrityError` loser re-reads and returns
  the winner's row, so a gateway webhook retry storm is always safe.
- **`useClinicCountry()` lives in the host** (`frontend/app/composables`),
  not this layer: the shared `CollectAmountModal` needs the same IN gate
  and host components can't import from a layer.

- **No `is_voided` flag.** Total reverso is `Refund(amount=Payment.amount)`.
  Don't reintroduce the legacy flag — the report stack relies on
  Refund rows being the only adjustment vector.
- **Allocations are gross; reads are net (#1030).** A refund belongs to
  the payment, so every read of "collected on a budget" or "on account"
  goes through `service.net_allocations(clinic_id)`, which gives each
  allocation its proportional share of the payment's refunds in cents
  (running-total split in `(created_at, id)` order, ROUND_HALF_UP — the
  rule `billing.service.split_refund` applies to invoice links). Never
  `sum(PaymentAllocation.amount)` for a balance. Billing's
  `payment_bridge` links gross amounts too, but sizes each link by its
  net after the refund split, so invoices follow the same net.
- **No paid-vs-invoiced metrics.** Reports must not subtract `paid` from
  `invoiced` or `earned` from `invoiced`. Dental clinics legitimately
  leave some treatments off the invoice; exposing that diff documents
  the operative and is a stopper for adoption. See ADR 0010.
- **No imports from odontogram or treatment_plan.** Earned data enters
  through event payloads only. Add fields to the publisher when needed —
  the snapshot pattern is the contract.
- **Allocations sum invariant** is enforced in the service, not the DB.
  Schemas validate at the boundary so 4xx never reach the workflow.
  The agent tool args (`tools.py`) call the same `check_allocation_target`
  / `check_allocation_sum` helpers from `schemas.py` — a tool that skips
  them lets a budget allocation without `target_id` hit
  `ck_alloc_target_consistency` (#1183).
- **Cross-clinic budgets** are rejected by the workflow. UI must filter
  budget pickers to current clinic — `AllocationTargetSelect` lists the
  patient's accepted/completed budgets from `/api/v1/budget/budgets`
  (issue #178: never ask reception for a UUID).
- **`on_account` is unlinked by design.** An anticipo touches neither
  invoices nor budgets until reassigned; the create modal says so
  under "Destino" and the ledger offers "Asignar a presupuesto…". Money
  allocated to a **budget** *is* mirrored onto that budget's invoices by
  billing (transactional `payment.allocated` subscriber) — that is
  billing's concern, this module only publishes.
- **Report windows on timestamps use the clinic's days.** `payment_date`
  is a local date; `refunded_at` / `performed_at` are instants. Filter them
  with `_clinic_day_range` (`>= start`, `< end`), and bucket with
  `.astimezone(zone).date()` — never UTC midnights (#909).
- **`Clinic.currency` snapshot.** Payments capture the clinic currency
  at write time. If a clinic ever switches currency, historical
  payments stay in the old one (correct behaviour).

## Related ADRs

- `docs/adr/0001-modular-plugin-architecture.md`
- `docs/adr/0003-event-bus-over-direct-imports.md`
- `docs/adr/0010-payments-as-primitive-module.md`
- `docs/adr/0019-transactional-event-handlers.md`

## CHANGELOG

See `./CHANGELOG.md`.

## Performer correction (#1818)

On `odontogram.treatment.performer_changed`, lock the matching clinic, patient and treatment entry with a null session and update only its professional. A missing standalone entry is valid. The request owns the transaction.

## Bulk performer corrections (#1818)

`LedgerService.reassign_session_performer` takes the validated target and locks
the exact session entry by clinic, patient, treatment and session. A change
publishes `payments.session_performer_changed` with `db=db` and the payload
`{clinic_id, patient_id, treatment_id, source_session_id, batch_id, old_performed_by,
new_performed_by, old_performed_by_name, new_performed_by_name, changed_by,
changed_by_name, occurred_at}`. The caller owns the transaction.
