---
module: budget
last_verified_commit: 0000000
---

# Budget — permissions

> _Scaffolded stub — replace with proper documentation when this module is next touched._

Returned by `BudgetModule.get_permissions()`
(relative names; the registry namespaces them as `budget.<name>`).

| Permission | Allows | Required by |
|------------|--------|-------------|
| `budget.read` | _Describe what this allows._ | _List the endpoints._ |
| `budget.write` | _Describe what this allows._ | _List the endpoints._ |
| `budget.admin` | _Describe what this allows._ | _List the endpoints._ |
| `budget.renegotiate` | _Describe what this allows._ | _List the endpoints._ |
| `budget.accept_in_clinic` | Capture in-clinic quote acceptance and issue single-use tablet signing links. | `POST /api/v1/budget/budgets/{budget_id}/accept-in-clinic`, `POST /api/v1/budget/budgets/{budget_id}/tablet-sign-link` |

### Public tablet-signing endpoints (Bearer token, no staff session)

- `GET /api/v1/budget/public/tablet-sign/current` — returns a closed allowlist of quote data for the tablet signing page (`Authorization: Bearer <token>`, rate-limited, `Cache-Control: no-store`).
- `POST /api/v1/budget/public/tablet-sign/current/sign` — consumes the single-use token under row locks and records in-clinic acceptance with the drawn PNG signature (`Authorization: Bearer <token>`, rate-limited, `Cache-Control: no-store`).

## Role assignment

See `backend/app/core/auth/permissions.py` for the canonical role table.

## Adding a new permission

1. Add the relative name to `get_permissions()` in
   `backend/app/modules/budget/__init__.py` (or `module.py`).
2. Add the namespaced form to the relevant role(s) in
   `backend/app/core/auth/permissions.py`.
3. Add a row to the table above.
4. Annotate the endpoint(s) with `Depends(require_permission(...))`.
5. Update `frontend/app/config/permissions.ts` if it gates UI.
