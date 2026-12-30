---
module: billing
last_verified_commit: 4c541872
---

# Billing — events

Per-module slice of [`docs/events-catalog.md`](../../events-catalog.md)
(auto-generated). Update both files when adding or removing events.

## Published

| Event | When | Payload | Subscribers |
|-------|------|---------|-------------|
| `invoice.issued` | `InvoiceWorkflowService.issue_invoice` publishes in the issuing transaction. | `clinic_id`, `invoice_id`, `patient_id`, `invoice_number`, `total`, `issued_by`, `occurred_at`, optional `on_account_application` | `patient_timeline` (same transaction, savepoint) |
| `invoice.paid` | `recalc_invoice_status` lands on `paid` and publishes in the balance update transaction. | `clinic_id`, `invoice_id`, `patient_id`, `invoice_number`, `total`, `total_paid`, `occurred_at` | `patient_timeline` (same transaction, savepoint), `verifactu` |
| `invoice.sent` | `POST /invoices/{id}/send` — published **transactionally** (`db=db`, ADR 0019). | `clinic_id`, `invoice_id`, `patient_id`, `send_method`, `recipient_email`, `custom_message`, `sent_by` (acting user) | `activity_journal`, `notifications` |


When the caller opts in at issue and money is applied, `on_account_application` records the net
`applied_amount` and the FIFO list of `links`, each with `payment_id` and
`gross_amount` before refunds. The same object is stored in the invoice's
`issued` history entry and in the patient's `invoice.issued` timeline data.
The event's occurrence time marks issuance, before any paid transition.

## Subscribed

| Event | Handler | Effect |
|-------|---------|--------|
| `payment.allocated` | `events.py:on_payment_allocated` (**transactional**, ADR 0019) | Reconcile `invoice_payments` with the payment's budget allocations (`payment_bridge.reconcile_payment`): impute FIFO over the budget's open invoices / unlink on reallocation, then recompute status. Issue #178. |
| `payment.refunded` | `events.py:on_payment_refunded` (**transactional**) | Recompute status of invoices whose `invoice_payments` link the refunded payment (`paid → partial`, `partial → issued`), then `reconcile_payment` so the unimputed rest of the payment covers a reopened invoice net of refunds (#1030), inside the refund's transaction. Locks the payment's budgets first. |
| `budget.cancelled` / `budget.rejected` / `budget.expired` | `events.py:on_budget_closed` (**transactional**) | Move the money of the budget's payments that is not linked to an issued invoice of that budget to `on_account` (`reallocate_payment`, history reason `budget closed`); links to issued invoices are kept and payments with refunds are left untouched (#2012). |
| `clinic.created` | `events.py:on_clinic_created` | Create the default `FAC` (invoice) and `RECT` (credit note) series when the clinic has none. |

## Adding a new event

1. Add the constant to `backend/app/core/events/types.py` (`EventType`).
2. Publish from a service method (after `flush`; pass `db=db` if a
   subscriber must react inside your transaction — ADR 0019).
3. Add the row to the table(s) above.
4. Run `python backend/scripts/generate_catalogs.py` to refresh the
   global catalog.
