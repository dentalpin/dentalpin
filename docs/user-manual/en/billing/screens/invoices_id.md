---
module: billing
screen: detail
route: /invoices/[id]
related_endpoints:
  - DELETE /api/v1/billing/invoices/{invoice_id}
  - DELETE /api/v1/billing/invoices/{invoice_id}/items/{item_id}
  - GET /api/v1/billing/invoices
  - GET /api/v1/billing/invoices/{invoice_id}
  - GET /api/v1/billing/invoices/{invoice_id}/history
  - GET /api/v1/billing/invoices/{invoice_id}/on-account-candidates
  - GET /api/v1/billing/invoices/{invoice_id}/payments
  - GET /api/v1/billing/invoices/{invoice_id}/pdf
  - GET /api/v1/billing/invoices/{invoice_id}/pdf/preview
  - GET /api/v1/billing/patients/{patient_id}/summary
  - GET /api/v1/billing/series
  - GET /api/v1/billing/settings
  - PATCH /api/v1/billing/invoices/{invoice_id}/billing-party
  - POST /api/v1/billing/invoices/{invoice_id}/apply-on-account
  - POST /api/v1/billing/invoices/{invoice_id}/credit-note
  - POST /api/v1/billing/invoices/{invoice_id}/issue
  - POST /api/v1/billing/invoices/{invoice_id}/items
  - POST /api/v1/billing/invoices/{invoice_id}/payments
  - POST /api/v1/billing/invoices/{invoice_id}/send-email
  - POST /api/v1/billing/invoices/{invoice_id}/void
  - PUT /api/v1/billing/invoices/{invoice_id}
  - PUT /api/v1/billing/invoices/{invoice_id}/items/{item_id}
related_permissions:
  - billing.read
  - billing.write
  - payments.record.write
  - billing.admin
related_paths:
  - backend/app/modules/billing/frontend/pages/invoices/[id]/index.vue
  - backend/app/modules/billing/router.py
last_verified_commit: 1eaf1b8
---

# Invoice detail

View of one invoice. Header with legal data (issuer, receiver, tax
ID, address), line items, totals, and a sidebar with linked
payments, history, and fiscal submission state (verifactu). From
here you issue, send to the patient, and — when appropriate — void
or issue a credit note.

When issuing a credit note for an invoice with collections, choose **Keep on account** to make eligible unrefunded payments available for another invoice, or **Decide later** to leave them linked. Decide later is the default. Payments that have any refund stay linked. Keeping money on account requires `payments.record.write` as well as `billing.write`. To return money to the patient, use **Refund**.

## At a glance

- **Linked quote and plan.** An invoice created from a quote links back to it and, when that quote came from a treatment plan, to the plan as well.
- **Legal data** — receiver (patient or third-party payer), tax ID,
  fiscal address, series + number (on `issued`). If the payer is
  not the patient, a *Different payer* chip is shown.
- **Linked payments.** A list of `invoice_payments` with amount and
  method, plus the **Collect** button (`issued`/`partial` invoices).
  The payment is recorded in the `payments` module and linked here in
  the same operation. If the invoice was created from a quote, the
  payment is allocated to that quote: the quote's *Paid* card and the
  patient record reflect it immediately. The reverse holds too:
  collecting on the quote applies to its issued invoices, and issuing
  an invoice from a quote that was already collected (deposit) makes
  the invoice born `paid`. Money refunded from the quote before the
  invoice is not counted: 1000 collected and 500 refunded pays a 500
  invoice, and its payment row shows 500. For a **manual invoice**
  (not linked to a quote), if the patient already has unlinked
  *on-account* payments, a hint near the balance shows the available
  amount and the **Apply payments on account** action opens a modal
  with candidates preselected oldest-first up to the balance due (linking
  the existing payment without duplicating money). The **Record payment**
  modal also warns when on-account money is available and offers a
  shortcut to apply it instead.
- **PDF.** Two formats: draft (watermarked preview) and final (after issue). The draft PDF shows the patient's current billing
  details (billing name, else the patient's name; tax id; billing
  address), the same data issuing will freeze on the invoice. PDF generation uses WeasyPrint. When a line uses a
  VAT type carrying a statutory note (e.g. the Spanish exemption,
  art. 20.Uno.5º LIVA, seeded by the `es` preset), the note prints in
  the legal-notices block. The footer shows the generation date and
  time in the clinic's timezone. When set in
  [Billing preferences](./settings_preferences.md), the PDF also
  prints the clinic's bank details and a custom footer text.
- **History.** Status changes and key events in chronological order.
- **VeriFactu.** When the module is installed, issuing the invoice
  queues the AEAT submission. State (`pending`, `sent`, `rejected`)
  is shown in the sidebar.

The **Historical** badge indicates a read-only imported invoice. You can consult the original date, amounts and lines. The actions to record a payment, send the invoice or create a credit note are unavailable.

## Issue an invoice

> Requires `billing.write`.

1. Check the recipient, amounts and items. Issued invoices cannot be edited.
2. If the tax ID is required and missing, select **Complete data** in the warning or the header. Save the billing data to return to the draft.
3. If **Issue** is available with a **No tax ID** notice, you can add the ID or proceed to confirmation. The clinic’s invoicing rules may still require it for this invoice. If accepted, the active series assigns the number and the invoice is frozen.

## View and send the PDF

With `billing.read`, choose **⋯ → View PDF** to review the invoice without downloading it. Drafts show a watermark.

With `billing.write`, choose **Send invoice** on an issued, partially paid or paid invoice. You can repeat the send. History records each request. Historical invoices are read-only.

- Email delivers the PDF as an attachment without requiring a link.
- For manual WhatsApp, choose **Open with PDF** in the tray to finish delivery.
- **Mark as sent** only records hand delivery.

When you issue a manual invoice with available on-account credit, you see the balance and how much you can apply. Choose **Apply** to use the oldest payments first, **Issue without applying** to keep the credit on account, or **Cancel** to return to the draft. If the balance drops before you confirm, only the remaining credit is applied. If it rises, the confirmed amount is the limit. The invoice lists the applied payments under **Payments** and shows **Paid** if fully covered or **Partially paid** if a balance remains. You can still use **Apply payments on account** after issue.

## Void or issue a credit note

> Voiding requires `billing.admin`; issuing a credit note requires
> `billing.write`.

- **Void** — marks the invoice as `void`. Its number stays in the
  history for audit. Admin only.
- **Create credit note** — issues a credit note tied to the source
  invoice's amounts. Goes through the same issuing workflow. All the
  credit notes of one invoice together, drafts included, cannot exceed
  its total; once it is fully credited, a new one is refused with the
  amount still creditable. Delete a draft credit note to free its amount.
  The original invoice keeps its fiscal status and displays the
  **Credited** badge (or **Partially credited** with the credited
  amount) alongside the credited line in the summary; its balance due is
  computed net of live credit notes, it is no longer marked overdue once
  fully credited, and **Record payment** / **Apply payments on account**
  are hidden (and enforced server-side).

## Permissions

| What you see / can do | Permission |
|-----------------------|------------|
| View invoice, PDF, history | `billing.read` |
| Edit draft, issue, send email, create credit notes | `billing.write` |
| Void an issued invoice | `billing.admin` |

## Troubleshooting

- **Cannot edit lines.** The invoice is no longer in `draft`. Void
  and issue a new one, or issue a partial credit note.
- **The downloaded PDF is the watermarked preview.** The invoice
  is in `draft` or `void`. The final PDF only exists for issued
  invoices.
- **VeriFactu is `rejected`.** Check the sidebar or the
  `verifactu` module for the reason. Usually requires editing
  issuer or receiver data and re-submitting manually. **Edit customer
  data** shows only if you can edit invoices; **Fix my fiscal data**
  only if you can edit the clinic settings (admin by default). Otherwise
  ask an administrator.
- **I collected from the patient record and the invoice is still
  unpaid.** The payment was left *on account* (no quote). For a
  **manual invoice** (no quote), click **Apply payments on account**
  right from the invoice detail screen to link the existing payment
  without creating a duplicate. For an invoice created from a quote, go
  to Administration → Payments and use **Assign to quote…** on that
  payment so it is applied automatically.
