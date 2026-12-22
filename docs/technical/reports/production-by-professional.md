---
module: reports
last_verified_commit: 0000000
---

# Production by professional API

`GET /api/v1/reports/payments/production-by-professional` requires the clinic
administrator role and the existing `reports.budgets.read` permission. The
route uses the clinic from the authenticated session.

| Query parameter | Default | Meaning |
| --- | --- | --- |
| `date_from`, `date_to` | Required | Inclusive ISO dates in the clinic's time zone. Invalid or reversed ranges return 422. |
| `professional_id` | All | A professional UUID, or `unassigned` for ledger entries with a null professional. |
| `format` | `json` | Use `csv` for a detail export. |
| `separator` | `,` | Use `;` to delimit CSV fields with semicolons. |
| `decimal_separator` | `.` | Use `,` for decimal commas. |
| `locale` | Catalog fallback order | Preferred catalog label locale. Session descriptions retain their original text. |

The JSON envelope contains `date_from`, `date_to`, `total` and
`professionals`. Each group has a professional ID and name, a total,
`treatments` with subtotals per catalog item, and `entries` in chronological
order. Sessions with a catalog item contribute to its treatment subtotal.
Amounts are serialized as decimal strings. The unassigned group has a
null professional ID. A former professional with no current clinic membership
keeps their own group, with no display name.

Every entry comes from `PatientEarnedEntry`, with the time and clinic filter
used by `GET /api/v1/payments/reports/by-professional`. The amount includes
any discount already booked in the ledger. Negative entries contribute their
signed amount. Refunds and credit notes have no effect on the production totals.

Teeth come from the linked odontogram treatment in the same clinic and chart.
Invoice status follows explicit treatment-to-budget-line-to-invoice-line
links to regular issued, partially paid or paid invoices for the same patient.
`paid` means every qualifying linked invoice has paid status. `invoiced`
means at least one is issued or partially paid. A null status means no
qualifying link could be confirmed, for example on a manually created or
historical invoice with no line link. Status applies to the linked invoices as
a whole and does not allocate collections to individual sessions.

The CSV has one row per entry, with professional identification, clinic date,
patient chart reference, treatment, session, teeth, amount and invoice status.
The chart reference is the internal patient UUID, the identifier available
on both supported schemas. It is empty if the chart cannot be resolved
within the clinic. Patient names, national IDs and contact details are excluded.
The filename is `production-by-professional-<date_from>_<date_to>.csv`.
Text cells use `csv_row`, while signed amount cells remain numeric.

The route lives in `reports` because `billing` depends on `payments`.
Reading invoice lines from `payments` would create a circular dependency.
`reports` declares the already transitively required `odontogram` module
directly to read the treatment's tooth numbers.
