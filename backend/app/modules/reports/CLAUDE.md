# Reports module

Cross-module reporting: billing, budgets, scheduling.

## Public API

Routes mounted at `/api/v1/reports/`.

`GET /payments/production-by-professional` delivers signed earned entries,
grouped by professional, with CSV export. The database sorts entries within
each group by date, patient or amount. Uses `reports.production.read`,
granted to administrators by default. See the [API contract](../../../../docs/technical/reports/production-by-professional.md).

## Dependencies

`manifest.depends = ["patients", "agenda", "catalog", "odontogram", "budget",
"billing", "payments", "treatment_plan"]`.
Production reads tooth numbers through the declared `odontogram` dependency.

## Permissions

`reports.billing.read`, `reports.budgets.read`,
`reports.scheduling.read`, `reports.financial.read`,
`reports.patient_stats.read`, `reports.operational.read` (v0.2.0;
the last two are reserved for the next families).

## Tools exposed

Agent tools in `tools.py` (wrap the report services, no logic duplicated).

| Tool | Category | Wraps | Permission |
|---|---|---|---|
| `billing_report` | READ | `BillingReportService.get_summary` | `reports.billing.read` |
| `top_clients_by_billing` | READ | `BillingReportService.top_clients_by_billing` | `reports.billing.read` |
| `scheduling_report` | READ | `SchedulingReportService.get_summary` | `reports.scheduling.read` |
| `financial_report` | READ | `FinancialReportService` aging + trend | `reports.financial.read` |

**Off-books boundary.** The billing tools expose the **invoice axis only**
(gross invoiced amounts). They strip paid / pending / overdue, because
those equal the invoiced-minus-collected diff clinics keep off-record.
The collection axis lives in `payments/tools.py`; the copilot system
prompt forbids surfacing the difference.

## Events emitted

None.

## Events consumed

None today — reports are computed on demand from underlying tables.

## Frontend slots exposed

| Slot | Ctx | Consumer |
|---|---|---|
| `reports.categories` | `{}` | **Deprecated** — kept for backwards compatibility only. The new `/reports` dashboard renders drill-down chips natively (including a hardcoded "Cobros" chip since `payments` is in `manifest.depends`). The slot is no longer rendered by the dashboard page, so any registered consumer becomes dormant. Future modules should use `reports.dashboard.widgets` instead. |
| `reports.dashboard.widgets` | `{ filters: Ref<{ from: string, to: string }> }` | Optional. Any module can inject a widget into the manager dashboard. The `filters` ref is the same one the native cards observe, so injected widgets share the date range without coordinating with the page. |

Reports never imports its slot consumers — the registry is the only
contract.

## Frontend slots consumed

`payments.reports.actions` adds the production link to the payments report
and forwards its active date range.

## Lifecycle

- `removable=False` — but a candidate for `removable=True` since this
  module owns no tables.

## Gotchas

- **Ownership.** Delegate corrections to the service that owns each record.
- **Per-line quote money goes through `budget.pricing`.** `BudgetItem.line_total`
  is before the quote's global discount; a per-line sum uses
  `allocate_global_discount` + `net_line_total` over the whole quote's items
  (#1638). `Budget.total` already includes it.
- **Aggregations should be paginated and indexed.** Don't issue
  unbounded scans across multi-million-row tables.
- **Permissions are per-report-family.** Adding a new report =
  adding a new permission, registry-prefixed.
- **Quote versions share a number.** Resend and duplicate create a new
  `Budget` row with the same `budget_number` and the next `version`. The
  patient billing summary (`get_patient_summary`) counts each number once
  in `total_budgeted` / `total_discount` (its latest live version, #1640);
  `work_in_progress` / `work_completed` stay per accepted row. The budget
  report (`services/budget.py`) still counts every version.

## Related ADRs

- `docs/adr/0001-modular-plugin-architecture.md`
- `docs/adr/0005-relative-permissions.md`

## CHANGELOG

See `./CHANGELOG.md`.

## Bulk performer corrections (#1818)

Both `GET /performed-treatments` and `POST /treatments/reassign-performer` require
`reports.production.reassign_performer` (admin by default). The list uses clinic
days and proposes a professional only for one non-cancelled appointment with
an active professional. The batch validates up to 200 unique pairs, with one
target for all rows or one per row. A single savepoint covers all changes.
Call `TreatmentService.reassign_performer` for standalone entries and
`LedgerService.reassign_session_performer` for sessions after validating the
target. Both carry the same batch ID. Never edit either model here.
