---
module: reports
last_verified_commit: eb40d31b
---

# Reports — permissions

Returned by `ReportsModule.get_permissions()`
(relative names; the registry namespaces them as `reports.<name>`).

| Permission | Allows | Required by |
|------------|--------|-------------|
| `reports.billing.read` | Billing summaries, overdue list, VAT, gaps | `GET /api/v1/reports/billing/summary`, `/billing/overdue`, `/billing/by-payment-method`, `/billing/by-professional`, `/billing/vat-summary`, `/billing/gaps` |
| `reports.budgets.read` | Budget summaries and breakdowns | `GET /api/v1/reports/budgets/summary`, `/budgets/by-professional`, `/budgets/by-treatment`, `/budgets/by-status` |
| `reports.production.read` | Read and export production by professional. Granted to administrators by default | `GET /api/v1/reports/payments/production-by-professional` (JSON and CSV) |
| `reports.production.reassign_performer` | Review earned entries and correct up to 200 treatments or sessions. Admin only by default. | `GET /api/v1/reports/performed-treatments`, `POST /api/v1/reports/treatments/reassign-performer` |
| `reports.scheduling.read` | Scheduling summaries and analytics | `GET /api/v1/reports/scheduling/*` |
| `reports.financial.read` | Outstanding aging buckets + issued trend (invoice axis only) | `GET /api/v1/reports/billing/aging`, `/billing/issued-trend` |
| `reports.patient_stats.read` | Patient demographics + visits | `GET /api/v1/reports/patients/demographics`, `/patients/visits` |
| `reports.operational.read` | Operational KPIs (visits/productivity) | `GET /api/v1/reports/operational/productivity` |

## Role assignment

Admin wildcard; dentist reads billing/scheduling/financial/patient-stats/operational;
hygienist reads scheduling/operational; assistant reads scheduling;
receptionist reads billing/scheduling/financial/patient-stats.

See `backend/app/modules/reports/__init__.py` for the canonical role table.

## Adding a new permission

1. Add the relative name to `get_permissions()` in
   `backend/app/modules/reports/__init__.py` (or `module.py`).
2. Add defaults for relevant roles in `manifest.role_permissions`. The administrator wildcard includes all registered permissions.
3. Add a row to the table above.
4. Annotate the endpoint(s) with `Depends(require_permission(...))`.
5. Update `frontend/app/config/permissions.ts` if it gates UI.
