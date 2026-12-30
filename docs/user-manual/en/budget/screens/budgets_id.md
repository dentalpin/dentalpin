---
module: budget
screen: detail
route: /budgets/[id]
related_endpoints:
  - DELETE /api/v1/budget/budgets/{budget_id}
  - DELETE /api/v1/budget/budgets/{budget_id}/items/{item_id}
  - GET /api/v1/budget/budgets
  - GET /api/v1/budget/budgets/{budget_id}
  - GET /api/v1/budget/budgets/{budget_id}/history
  - GET /api/v1/budget/budgets/{budget_id}/pdf
  - GET /api/v1/budget/budgets/{budget_id}/pdf/preview
  - GET /api/v1/budget/budgets/{budget_id}/pdf/signed
  - GET /api/v1/budget/budgets/{budget_id}/signature
  - GET /api/v1/budget/budgets/{budget_id}/versions
  - POST /api/v1/budget/budgets
  - POST /api/v1/budget/budgets/{budget_id}/accept
  - POST /api/v1/budget/budgets/{budget_id}/accept-in-clinic
  - POST /api/v1/budget/budgets/{budget_id}/cancel
  - POST /api/v1/budget/budgets/{budget_id}/duplicate
  - POST /api/v1/budget/budgets/{budget_id}/items
  - POST /api/v1/budget/budgets/{budget_id}/reject
  - POST /api/v1/budget/budgets/{budget_id}/renegotiate
  - POST /api/v1/budget/budgets/{budget_id}/resend
  - POST /api/v1/budget/budgets/{budget_id}/send
  - POST /api/v1/budget/budgets/{budget_id}/send-reminder
  - POST /api/v1/budget/budgets/{budget_id}/set-public-code
  - POST /api/v1/budget/budgets/{budget_id}/tablet-sign-link
  - POST /api/v1/budget/budgets/{budget_id}/unlock-public
  - PUT /api/v1/budget/budgets/{budget_id}
  - PUT /api/v1/budget/budgets/{budget_id}/items/{item_id}
related_permissions:
  - budget.read
  - budget.write
  - budget.admin
  - budget.renegotiate
  - budget.accept_in_clinic
related_paths:
  - backend/app/modules/budget/frontend/pages/budgets/[id].vue
  - backend/app/modules/budget/router.py
last_verified_commit: 1eaf1b86
---

# Budget detail

Full view of one budget: header with patient info, a main column
with the line items and totals, and a sidebar with actions, metadata,
and the payments card contributed by the payments module. This is
where the budget moves through `draft → sent → accepted` and gets
signed, invoiced, or renegotiated.

## At a glance

- **Net price per line.** Each line shows what the patient pays after the line discount **and** its share of the global discount, with the pre-discount price struck through. The footer discount and VAT follow the same rule (VAT on the discounted base), matching the invoice.
- **A percentage discount is at most 100 %.** On a line or as the global discount, a higher percentage is refused when you save (#1241). An amount discount larger than the line is simply capped at the line.
- **Two-column layout.** Left: budget line items with catalog item,
  tooth, surfaces, quantity, discount, and VAT. Right (top to
  bottom): **payments** card (slot `budget.detail.sidebar`, filled
  by `payments`; it also lists payments collected from this quote's
  issued invoices, and what is collected here is applied to those
  invoices), **totals** (subtotal, discount, VAT, total),
  **info** (number, version, validity, creator, linked plan).
- **Refunds count against the payments card.** *Collected* is net of
  refunds: a refunded payment no longer counts, and its row shows the
  original amount struck through next to what is left. A partial refund
  of a payment split between this quote and other targets (another
  quote, money on account) is shared in proportion to each part (#1030).
- **Status chip** in the header. Available actions depend on it.
- **Versioning.** Each renegotiation creates a new version linked
  via `parent_budget_id`; history is shown under *Version history*.
- **Signature and PDFs.** Acceptance stores a `BudgetSignature` and
  the SHA-256 fingerprint of the PDF rendered at acceptance. The
  signed download renders a fresh PDF and displays that fingerprint.
  The unsigned PDF is also available.
- **Create invoice.** When the budget is *accepted* and still has
  uninvoiced items, a *Create invoice* button appears and takes you
  to `/invoices/from-budget/{id}`.

## Edit lines

> Requires `budget.write` and `draft` status.

> **Quote linked to a treatment plan:** lines cannot be added or
> removed here (the API answers `409`). Treatments are added and
> removed **from the plan**, which mirrors them onto the quote. You can
> still edit a line's price, discount or VAT.

1. Click **Edit** on a line or **Add item** below the table.
2. Change catalog item, tooth, surfaces, quantity, discount, or
   VAT. Totals recompute on save.
   When adding an item, the **Line total** in the dialog is the amount
   the line will show: the catalog item's VAT included, and an absolute
   discount never takes it below zero (the global discount comes later).
3. The backend rewrites the totals invariant on save (no `update`
   event yet).

## View and send the PDF

With `budget.read`, choose **⋯ → View PDF** to review the quote without downloading it. Drafts show a watermark. The signed PDF download remains separate.

1. With `budget.write`, choose **Send to patient** and select a channel. Email queues the quote as a PDF attachment alongside the [public link](./p_budget_token.md) (unless disabled in Notification settings).
2. For manual WhatsApp, finish in the tray using **Open with PDF**. **Mark as sent** only records hand delivery.
3. In `sent`, choose **Send again** to deliver the same version. History records the new send and reminders count from that date. The status stays the same.

## Accept or reject

> Requires `budget.write` for online acceptance,
> `budget.accept_in_clinic` for in-clinic signed acceptance.

1. **Accept (online)** — used when the patient accepts via the
   public link. Creates a `BudgetSignature` and a signed PDF.
   Publishes `budget.accepted`.
2. The budget detail page includes an acceptance or rejection form
   with the signer’s name and relationship to the patient.
3. **Reject** — records a reason and publishes `budget.rejected`.

## Renegotiate

> Requires `budget.renegotiate`.

1. Click **Renegotiate**. Creates a new version linked to the
   current one; the previous becomes historical.
2. Edit items and save. Publishes `budget.renegotiated`.

## Resend (new version of a finished quote)

> Requires `budget.write`. Only visible while the quote is
> *rejected*, *expired* or *cancelled*.

1. Click **Resend**. A new draft (version +1) is created with the
   same lines and a fresh public link, and the screen navigates to it.
   Its validity starts today and runs for the clinic's default validity
   days, so a resent expired quote is not born expired. A quote without
   an expiry date stays without one.
2. The linked treatment plan automatically follows the new version
   (`budget.superseded` event); its status is untouched.
3. Edit the draft if needed and send it to the patient. If the plan
   was *closed as rejected by the patient* and the patient accepts
   this new version, the plan auto-reactivates to *In progress*.

## Permissions

| What you see / can do | Permission |
|-----------------------|------------|
| View detail, lines, version history, download PDF | `budget.read` |
| Edit lines, send, accept online, reject, cancel, duplicate, resend | `budget.write` |
| Accept by signing in-clinic | `budget.accept_in_clinic` |
| Renegotiate (create a new version) | `budget.renegotiate` |
| Delete | `budget.admin` |

## Troubleshooting

- **No *Create invoice* button.** The budget is not accepted yet
  (valid: `accepted`), or it already has a non-cancelled invoice,
  or every item is already invoiced
  (`invoiced_quantity == quantity`).
- **Cannot edit lines.** The budget is no longer in `draft`. To
  change prices or quantities on a sent/accepted budget you must
  **renegotiate** (requires `budget.renegotiate`).
- **No payments card.** The `payments` module is not installed.
  The sidebar shows only totals and info.
- **Signed PDF returns 404.** The budget is not accepted yet — the
  signed PDF only exists from the `accepted` state on.
- **An action failed.** The error toast shows the reason the server
  gave, not a generic message. The common ones are *Cannot send
  empty budget* (add at least one line first), *Patient has no email
  address* (fill it in on the patient record, or untick *Send email*
  and mark it as delivered by hand).
