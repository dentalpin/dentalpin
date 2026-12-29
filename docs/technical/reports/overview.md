---
module: reports
last_verified_commit: acdbe92ac
---

# Reports — technical overview

Reports aggregates billing, budgets, scheduling, production and operational
data. Production corrections use a separate permission. The reports module
delegates all writes to the owners of the records.

## Families

- **billing / budgets / scheduling** — the original families
  (per-endpoint list under API surface below).
- **financial** (roadmap #230) — invoice-axis only (never payments):
  `GET /billing/aging` (outstanding buckets) +
  `GET /billing/issued-trend` (issued totals over time), both under
  `reports.financial.read`, plus the `financial_report` copilot tool.
  An off-books guard test pins the invoice-axis scope.
- **patient-stats** (roadmap #230) — `GET /patients/demographics`
  (age bands, sex split) + `GET /patients/visits` (first vs
  returning), under `reports.patient_stats.read`, plus the
  `patient_stats_report` copilot tool.
- **operational** (roadmap #230) — `GET /operational/productivity`
  (per-professional completed visits, cabinets, plan pipeline counts),
  under `reports.operational.read`, plus the `operational_report`
  copilot tool. Reads agenda + treatment_plan.
- **production** — [earned ledger detail by professional](./production-by-professional.md),
  with CSV export. Uses `reports.production.read`, granted to administrators by default.

## API surface

- `GET /api/v1/reports/billing/by-payment-method`
- `GET /api/v1/reports/billing/by-professional`
- `GET /api/v1/reports/billing/gaps`
- `GET /api/v1/reports/billing/overdue` — rows capped by `limit`
  (default 200, max 1000), oldest due date first; `total` and
  `total_balance_due` cover every overdue invoice (#1501)
- `GET /api/v1/reports/billing/summary`
- `GET /api/v1/reports/billing/vat-summary`
- `GET /api/v1/reports/budgets/by-professional`
- `GET /api/v1/reports/budgets/by-status`
- `GET /api/v1/reports/budgets/by-treatment`
- `GET /api/v1/reports/budgets/summary`
- `GET /api/v1/reports/payments/production-by-professional`
- `GET /api/v1/reports/scheduling/by-cabinet`
- `GET /api/v1/reports/scheduling/by-day-of-week`
- `GET /api/v1/reports/scheduling/by-professional`
- `GET /api/v1/reports/scheduling/duration-variance`
- `GET /api/v1/reports/scheduling/first-visits`
- `GET /api/v1/reports/scheduling/funnel`
- `GET /api/v1/reports/scheduling/punctuality`
- `GET /api/v1/reports/scheduling/summary`
- `GET /api/v1/reports/scheduling/waiting-times`

- `GET /api/v1/reports/performed-treatments` lists clinic production by patient, date and current professional.
- `POST /api/v1/reports/treatments/reassign-performer` accepts up to 200 unique treatment and session pairs. Supply `performed_by` once for the batch or on every item. The result includes the batch ID and updated and skipped counts.

## Frontend

- `/reports/reassign-performer` → review and confirm corrections with `reports.production.reassign_performer`.

- `backend/app/modules/reports/frontend/pages/reports/index.vue` → `/reports`
- `backend/app/modules/reports/frontend/pages/reports/billing.vue` → `/reports/billing`
- `backend/app/modules/reports/frontend/pages/reports/budgets.vue` → `/reports/budgets`
- `backend/app/modules/reports/frontend/pages/reports/scheduling.vue` → `/reports/scheduling`
- `/reports/payments/production-by-professional` → production detail for users with the production permission.

## Permissions

`billing.read`, `budgets.read`, `scheduling.read`

See [`./permissions.md`](./permissions.md) for the full role mapping.

## Events

- **Emits:** _(none)_
- **Subscribes:** _(none)_

module participates in the event bus).

## See also

- Module CLAUDE notes: `backend/app/modules/reports/CLAUDE.md`
- [Documentation portal contract](../../technical/documentation-portal.md)
