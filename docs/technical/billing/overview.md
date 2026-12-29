---
module: billing
last_verified_commit: acdbe92
---

# Billing — technical overview

> _Scaffolded stub — replace with proper documentation when this module is next touched._

Auto-discovered facts about the `billing` module. See the module's
own notes at `backend/app/modules/billing/CLAUDE.md` for context
the scaffold could not infer.

## API surface

- `DELETE /api/v1/billing/invoices/{invoice_id}`
- `DELETE /api/v1/billing/invoices/{invoice_id}/items/{item_id}`
- `GET /api/v1/billing/invoices`
- `GET /api/v1/billing/invoices/{invoice_id}`
- `GET /api/v1/billing/invoices/{invoice_id}/history`
- `GET /api/v1/billing/invoices/{invoice_id}/on-account-candidates`
- `GET /api/v1/billing/invoices/{invoice_id}/payments`
- `GET /api/v1/billing/invoices/{invoice_id}/pdf`
- `GET /api/v1/billing/invoices/{invoice_id}/pdf/preview`
- `GET /api/v1/billing/patients/{patient_id}/summary`
- `GET /api/v1/billing/series`
- `GET /api/v1/billing/issue-requirements`
- `GET /api/v1/billing/settings`
- `PATCH /api/v1/billing/invoices/{invoice_id}/billing-party`
- `POST /api/v1/billing/invoices`
- `POST /api/v1/billing/invoices/from-budget/{budget_id}`
- `POST /api/v1/billing/invoices/{invoice_id}/apply-on-account`
- `POST /api/v1/billing/invoices/{invoice_id}/credit-note`
- `POST /api/v1/billing/invoices/{invoice_id}/issue`
- `POST /api/v1/billing/invoices/{invoice_id}/items`
- `POST /api/v1/billing/invoices/{invoice_id}/payments`
- `POST /api/v1/billing/invoices/{invoice_id}/send-email`
- `POST /api/v1/billing/invoices/{invoice_id}/void`
- `POST /api/v1/billing/payments/{payment_id}/void`
- `POST /api/v1/billing/series`
- `POST /api/v1/billing/series/{series_id}/reset`
- `PUT /api/v1/billing/invoices/{invoice_id}`
- `PUT /api/v1/billing/invoices/{invoice_id}/items/{item_id}`
- `PUT /api/v1/billing/series/{series_id}`
- `PUT /api/v1/billing/settings`

## Frontend

- `backend/app/modules/billing/frontend/pages/invoices/index.vue` → `/invoices`
- `backend/app/modules/billing/frontend/pages/invoices/[id]/index.vue` → `/invoices/[id]`
- `backend/app/modules/billing/frontend/pages/invoices/[id]/edit.vue` → `/invoices/[id]/edit`
- `backend/app/modules/billing/frontend/pages/invoices/from-budget/[budgetId].vue` → `/invoices/from-budget/[budgetId]`
- `backend/app/modules/billing/frontend/pages/invoices/new.vue` → `/invoices/new`
- `backend/app/modules/billing/frontend/pages/settings/invoice-series/index.vue` → `/settings/invoice-series`

## Permissions

`read`, `write`, `admin`

See [`./permissions.md`](./permissions.md) for the full role mapping.

## Events

- **Emits:** _(none)_
- **Subscribes:** _(none)_

module participates in the event bus).

## See also

- Module CLAUDE notes: `backend/app/modules/billing/CLAUDE.md`
- [Documentation portal contract](../../technical/documentation-portal.md)

## Draft billing data (#1627)

Invoice detail and the issue requirements endpoint expose a read-only `recipient_tax_id_required` flag. It is true when the active clinic has no registered country hook. Otherwise the hook decides at issue time. A false flag does not guarantee acceptance. The creation pages read `GET /api/v1/billing/issue-requirements` and default to the required wording if unavailable. Draft detail reads the flag from `GET /api/v1/billing/invoices/{invoice_id}`.

## Credited invoices and net balance (#1841, #1844)

`InvoiceResponse`, `InvoiceDetailResponse` and `InvoiceListResponse` expose two derived (non-persisted) fields computed from live credit notes (`status NOT IN ('draft', 'cancelled', 'voided')` and `deleted_at IS NULL`):

- `credited_total`: positive `Decimal` sum of `-credit_note.total` targeting this invoice.
- `is_fully_credited`: `True` when the operational invoice has a positive total and `credited_total >= total`.

For non-credit-note operational invoices, `balance_due` is computed as `max(total - credited_total - net_paid, 0)`. Fiscal `status` in the database stays unchanged by credit notes (`recalc_invoice_status` uses `total - net_paid` only). `open_receivable_conditions` and `overdue_invoice_conditions` exclude fully credited originals, and `POST /invoices/{invoice_id}/payments`, `POST /invoices/{invoice_id}/apply-on-account`, `GET /invoices/{invoice_id}/on-account-candidates`, and `payment_bridge` enforce the net cap and reject collections on fully credited originals (HTTP `409`).


## On-account payments at issue (#1779)

Use the clinic-scoped candidates endpoint to preview available payments on
an eligible manual draft. Amounts are net of refunds. The issue request
accepts `apply_on_account` (defaults to `false`) and an optional positive
`on_account_amount` in the invoice currency that caps the net application.
Only `true` enables the shared invoice payment allocator. On confirmation,
the allocator uses the latest eligible balance, the invoice balance and
the optional confirmed cap. Issuing succeeds even if no credit is left.
