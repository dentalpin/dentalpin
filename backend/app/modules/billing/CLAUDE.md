# Billing module

The invoice list uses `fold_contains` for patient names and escaped `icontains` for invoice numbers.

Invoices, payments, credit notes, PDF generation.

## Document delivery (#1714)

Use `InvoicePDFService.render` for staff previews, downloads and email attachments. It applies the clinic compliance hook, VAT notices and payment summary before rendering. Keep patient-access logging on the HTTP routes. The send action requires `billing.write` and an issued, partial or paid non-historical invoice.

## Public API

Routes mounted at `/api/v1/billing/`.

## Dependencies

`manifest.depends = ["patients", "catalog", "budget", "payments"]`
(billing → payments only; see ADR 0010).

`earned_entries.py` provides the plan deletion preview and invoice check.
The invoice line links to a treatment through its budget item. Any live
line, including a partial invoice or draft, protects all sessions of that
treatment. A missing link only raises a warning because manual or imported
lines cannot be assigned reliably to a session.

## Permissions

`billing.read`, `billing.write`, `billing.admin`.

## Tools exposed

Agent tools in `tools.py` — **READ ONLY** (no issuing/voiding: invoice
emission stays manual; Veri*Factu chaining is irreversible).

| Tool | Category | Wraps | Permission |
|---|---|---|---|
| `list_invoices` | READ | `InvoiceService.list_invoices` | `billing.read` |
| `get_invoice` | READ | `InvoiceService.get_invoice(include_payments=False)` | `billing.read` |

**Off-books boundary.** Invoice axis only: no paid/pending amounts, no
payments join — `get_invoice` is hard-wired to
`include_payments=False` so the two axes can't be juxtaposed. Enforced
by tests in `tests/test_module_tools.py`.

## Events emitted

- `invoice.issued` — published with the issuing session. When a manual invoice applies on-account payments, the payload and issue history carry `on_account_application`.
- `invoice.sent`
- `invoice.paid` — published with the session that recalculates the balance.

## Events consumed

| Event | Handler | Mode | Effect |
|---|---|---|---|
| `payment.allocated` | `events.py:on_payment_allocated` | transactional (ADR 0019) | `payment_bridge.reconcile_payment` — mirror the payment's budget allocations onto `invoice_payments` of that budget's open invoices (FIFO, preferred invoice first via `context.prefer_invoice_id`), unlink LIFO on reallocation, recompute status. Issue #178. |
| `payment.refunded` | `events.py:on_payment_refunded` | transactional | Lock the payment's budgets, recompute status of invoices linked to the refunded payment, then `reconcile_payment` (#1030: the unimputed rest of the payment covers a reopened invoice). |
| `budget.cancelled` / `budget.rejected` / `budget.expired` | `events.py:on_budget_closed` | transactional | Move the money of the budget's payments that is not linked to an issued invoice of that budget to `on_account` (`reallocate_payment`, history reason `budget closed`); links to issued invoices are kept and payments with refunds are left untouched (#2012). |
| `clinic.created` | `events.py:on_clinic_created` | own session (published after setup commits) | Default `FAC` / `RECT` series. |

The legacy ``budget.completed`` subscription was removed in 2026-04 —
that event was never published.

## Lifecycle

- `removable=False`. Fiscal data has legal retention (see verifactu
  module for AEAT specifics).

## Gotchas

- **Applying on-account payments at issue requires explicit opt-in.**
  `GET /invoices/{id}/on-account-candidates` also serves eligible manual drafts
  with `billing.read`. `POST /invoices/{id}/issue` uses the existing allocator
  only with `apply_on_account: true`. `on_account_amount` optionally caps the
  net amount at what the user confirmed. Availability is recalculated from
  locked payment rows, net of refunds and oldest first, inside the issuing
  transaction. If the balance falls, the invoice still issues with the
  applicable amount. Budget invoices use the existing sweep and credit notes
  retain their regular issue path.

- **A series prefix is unique per clinic, not per series type.**
  `uq_invoice_series_clinic_prefix` covers `(clinic_id, prefix)`, so a
  credit-note series cannot borrow an invoice series' prefix. Both
  `POST /series` and `PUT /series/{id}` catch the `IntegrityError` and
  return **409** rather than pre-checking with a SELECT — a
  select-then-insert leaves a window where two concurrent creates both
  pass. It is the table's only unique constraint, which is what makes
  labelling the violation safe.

- **GDPR erasure retains the invoice's fiscal snapshot.**
  `erasure.BillingErasureContributor` owns the `billing` coverage scope
  (ADR 0038, #657) and writes nothing: an issued document must stay as
  issued, and an e-invoice already registered with the tax authority
  cannot be altered at all (Art. 17(3)(b)). It declares `email`
  (`billing_email`) and `identity` (`billing_tax_id`, the patient's
  NIF/CIF); `phone` is not held here. Adding a patient contact column to
  the snapshot means updating that declaration.

- **`BudgetItem.invoiced_quantity` is a derived cache, never a
  counter.** `service.resync_invoiced_quantities` recomputes it from the
  live `invoice_items` (credit-note lines subtract, deleted/voided
  documents don't count). Call it after any mutation of a line carrying
  `budget_item_id` — `create_from_budget`, void/delete, item edits and
  credit notes already do. Never `+=`/`-=` it by hand (issue #175).
- **"Today" is the clinic's, never the server's.** The server runs on
  UTC; an invoice's default `issue_date` and the year in its number come
  from `clinic_today(ctx.clinic.timezone)` (`app/core/utils/dates.py`),
  passed into `issue_invoice(today=…)` and on to `generate_number`. Keep
  the two on the same value — the number embeds the year.
- **The sequential is unique per (series, fiscal year), not per
  series.** A `reset_yearly` series (the default) restarts at 1 each
  year; `generate_number` returns the year it drew in and the workflow
  stores it on `Invoice.fiscal_year`. The backstop index is
  `(series_id, fiscal_year, sequential_number)` `NULLS NOT DISTINCT`
  (`bil_0006`, #689). Anything that writes `sequential_number` must write
  `fiscal_year` with it; anything that groups sequentials by year
  (the gap report) reads `fiscal_year`.
- **Switching `reset_yearly` on sets `last_reset_year` to the clinic's
  current year** (`update_series(today=…)`, #1184). A continuous series
  keeps its creation year there, so without it `generate_number` would
  restart the count mid-year and collide with numbers already issued.
  Only the off→on switch touches it: re-saving a yearly series must not
  cancel a pending January reset.
- **Compliance hooks live in compliance modules**, not here. The
  `verifactu` module attaches via `BillingComplianceHook` on
  `invoice.issued` to chain into AEAT. Don't import verifactu from
  billing — the relation is via hooks + events.
- **PDF generation uses WeasyPrint** (`pdf.py`). Requires the system
  fonts present in the production image.
- **Quote discounts are always folded into invoice lines.**
  `create_from_budget` stores the line discount + the prorated global
  discount share (`budget.pricing.allocate_global_discount`) on each
  `InvoiceItem` — absolute (prorated by invoiced quantity) unless a
  percentage line discount is the only discount. Never add an
  invoice-level discount: Verifactu derives `BaseImponible` per line
  from `line_subtotal - line_discount` and `ImporteTotal` from
  `invoice.total`; a header discount would desync the AEAT record
  (issue #167). The from-budget wizard mirrors this via
  `items[].global_discount_share` from the budget API. A part's share
  is rounded to the cent, so the part that invoices a line's last
  remaining units takes the rest of the line's discount
  (`_invoiced_discounts`: live documents only, credit notes netted)
  and the parts add up to the quote (#1563). The wizard preview still
  prorates, so that last part can preview a cent off.
- **A credit note's discount is negative like its line** (#1013).
  `discount_value` stays positive; `calculate_item_totals` gives
  `line_discount` the line's sign, and a partial note takes its share of an
  absolute discount. Never compare either against 0 with `> 0` downstream.
- **A percentage line discount is capped at 100 (#1241)** with
  `budget.pricing.check_percentage_cap`: in the item schemas (422) and, for
  a partial update, on the merged pair in `InvoiceItemService.update_item`
  (400) — only when the request sends the type or value, so lines stored
  above 100 before the cap stay editable. `create_from_budget` copies a
  budget line's stored percentage without checking it, so old budgets
  still invoice.
- **A line edit is a partial update, and `null` clears** (#743, #1465).
  `PUT /invoices/{id}/items/{item_id}` applies only the keys sent: the
  edit modal sends `null` for an emptied discount, treatment, tooth or
  surfaces, never `undefined` (which drops the key and keeps the old
  value). A changed `catalog_item_id` is checked against the clinic and
  the item's `catalog_item` is refreshed, since the loaded relationship
  still points at the old treatment.
- **Frontend line math is one helper: `frontend/utils/lineAmounts.ts`**
  (#1032). It mirrors `InvoiceService.calculate_item_totals`: discount
  (absolute capped at the line) before VAT, each line amount rounded to
  cents on its own, invoice totals summed from the rounded lines. The New
  invoice page, the Invoice from quote page (#1907) and both item modals
  use it; don't inline another copy.
- **Credit notes** are issued via the same workflow as invoices,
  flagged via the document type. Don't introduce a parallel pipeline.
- **"Overdue" is one predicate: `service.overdue_invoice_conditions`.**
  An issued credit note stays `issued` with a negative total and a
  0-day term, and a rectified original stays `issued` in the DB for
  fiscal fidelity, so a bare `issued/partial` + `due_date < today`
  filter would list both as overdue forever (#1090, #1844). The list
  filter and the reports' overdue count, list and totals all use
  `overdue_invoice_conditions`; any new overdue surface must too. It
  builds on `service.open_receivable_conditions` (issued or partial,
  not history, not a credit note, and not fully covered by live credit
  notes via `credited_totals_subquery`), which `service.open_receivables`
  and the reports' aging buckets share (#1201, #1312, #1844).
  `compute_credited_totals` uses the same subquery; `compute_paid_summaries_for_invoices`
  returns `balance_due = max(total - credited_total - net_paid, 0)` for
  original invoices (leaving credit notes unchanged), while
  `recalc_invoice_status` still computes fiscal status from
  `total - total_paid` alone so credit notes never flip an unpaid
  invoice to `paid`. Both `POST /invoices/{id}/payments`,
  `apply_on_account` and `payment_bridge` enforce the net balance cap
  and reject fully credited originals (#1841).
- **Writes to a draft lock it**: load it with
  `InvoiceService.get_invoice(..., for_update=True)`, then check the status
  (#1793). Issuing takes the same lock.
- **Budget ↔ invoice bridge (`payment_bridge.py`, issue #178).** One
  rule: money allocated to a budget is money for that budget's
  invoices. Three entry points, all in-tx: the `payment.allocated`
  subscriber, `issue_invoice` (sweeps anticipos already collected on
  the quote into the fresh invoice — it may be born `paid`), and the
  orchestrator `POST /invoices/{id}/payments` (allocates to
  `invoice.budget_id` when set, `on_account` + explicit link for manual
  invoices). `reconcile_payment` is idempotent (objective − current);
  never write `invoice_payments` for a from-budget invoice anywhere
  else. Lock order is **budget row → invoice rows** (`lock_budget`).
  Imputation is **net of refunds** (#1030): the objective and the links
  stay gross, but a new link is sized (`_gross_for_net`) so that its net
  after its `allocate_refunds` share covers the balance. 1000 collected
  and 500 refunded pays a 500 invoice with a 1000 link; a fully refunded
  payment is not linked. So a link's `amount` can exceed its invoice's
  total. Never show or sum it raw: `imputed_link_amounts` gives what the
  link brought to the invoice (amount less the share of refunds recorded
  before the link, `refund_predates_link`); the invoice responses carry it
  as `imputed_amount`, and reports / accounting export use it. Links written before #1030 are not migrated:
  such an invoice stays short until the payment is reconciled again (a
  reallocation, another refund of it, or issuing another invoice of the
  budget), which imputes the payment's unlinked rest net of refunds.
- **Historical invoices are read-only.** The migration importer sets
  `is_historical` on new imported invoices. Their issue date and fiscal
  totals count in billing reports, with zero paid and zero due in the
  operational summary. The payment bridge, accountant export and live
  compliance workflows exclude historical invoices.
- **`compute_paid_summary` is the only paid arithmetic.** Refunds are
  subtracted proportionally there; any other surface (reports' patient
  summary, lists) must reuse it / `compute_paid_summaries_for_invoices`
  instead of summing `invoice_payments.amount` raw.
- **A refund is split over the payment's links in cents, once**
  (`split_refund` / `allocate_refunds` / `refund_shares_for_payments`,
  #1315). Shares are the steps of the HALF_UP-rounded running total over
  *all* links of the payment in `(created_at, id)` order, so they add up to
  the refund; never round a share per link on its own. Several refunds are
  split on their running total in `(refunded_at, id)` order, never one by
  one (that drifted: a fully refunded invoice showed -0.01 paid); a share
  that would step to -0.01 is taken from that refund's largest share
  instead. The accountant export reads the same split. Because a changed link can move a cent onto another invoice,
  `reconcile_payment` recomputes the status of every invoice still linked
  to the payment, not only the touched ones.

## Related ADRs

- `docs/adr/0001-modular-plugin-architecture.md`
- `docs/adr/0003-event-bus-over-direct-imports.md`
- `docs/adr/0010-payments-as-primitive-module.md`
- `docs/adr/0019-transactional-event-handlers.md`

## CHANGELOG

See `./CHANGELOG.md`.

## Billing party on drafts

Drafts store no billing data. `InvoiceWorkflowService.issue` snapshots `Patient.effective_billing_name` / `effective_billing_tax_id` (explicit billing fields, else patient name and DNI/NIE — never a passport). The columns come from `workflow.patient_billing_snapshot(patient)`; the draft PDF renders that same dict instead of the empty columns, so the copy a patient checks matches what issuing freezes (#1103). A country hook whose personal ID is not a tax ID sets `BillingComplianceHook.national_id_is_tax_id = False` (india_gst: an Aadhaar is not a GSTIN); then both the snapshot and the draft PDF take only the explicit `billing_tax_id` (#1684). Issued documents always print their stored snapshot. `has_complete_billing_info` is the same rule, so the UI warning and the issue gate agree when the default rule applies. The from-budget wizard reads `POST /api/v1/payments/summary/by-budgets` to hide payment terms on fully collected budgets (`payments` is in `depends`).

## Draft billing data (#1627)

Invoice detail and the issue requirements endpoint expose a read-only `recipient_tax_id_required` flag. It is true when the active clinic has no registered country hook. Otherwise the hook decides at issue time. A false flag does not guarantee acceptance. The creation pages read `GET /api/v1/billing/issue-requirements` and default to the required wording if unavailable. Draft detail reads the flag from `GET /api/v1/billing/invoices/{invoice_id}`.
