---
module: odontogram
last_verified_commit: 9d65f70c
---

# Odontogram — permissions

> _Scaffolded stub — replace with proper documentation when this module is next touched._

Returned by `OdontogramModule.get_permissions()`
(relative names; the registry namespaces them as `odontogram.<name>`).

| Permission | Allows | Required by |
|------------|--------|-------------|
| `odontogram.read` | _Describe what this allows._ | _List the endpoints._ |
| `odontogram.write` | _Describe what this allows._ | _List the endpoints._ |
| `odontogram.treatments.read` | _Describe what this allows._ | _List the endpoints._ |
| `odontogram.treatments.write` | Create, edit, perform and remove a treatment. Preview pricing for a new treatment. | `POST /api/v1/odontogram/patients/{patient_id}/treatments`, `POST /api/v1/odontogram/patients/{patient_id}/treatments/price-preview`, `PUT /api/v1/odontogram/treatments/{id}`, `PATCH /api/v1/odontogram/treatments/{id}/perform`, `DELETE /api/v1/odontogram/treatments/{id}` |
| `odontogram.treatments.reassign_performer` | Change the professional of a performed treatment. Admin only by default. | `PATCH /api/v1/odontogram/treatments/{id}/performer` |
| `odontogram.treatments.price_override` | Override the catalog total when recording or marking a treatment as performed. Admin and dentist have this permission by default. | `POST /api/v1/odontogram/patients/{patient_id}/treatments` and `PATCH /api/v1/odontogram/treatments/{id}/perform` when `price` is supplied |

## Role assignment

Admin retains `*`. Dentist has exactly `odontogram.read`, `odontogram.write`, `odontogram.treatments.read`, `odontogram.treatments.write` and `odontogram.treatments.price_override`. Startup reconciles the system role and removes its former `odontogram.*` grant. Review custom wildcards separately.

## Adding a new permission

1. Add the relative name to `get_permissions()` in
   `backend/app/modules/odontogram/__init__.py` (or `module.py`).
2. Add the relative name to the relevant roles in `manifest.role_permissions`.
3. Add a row to the table above.
4. Annotate the endpoint(s) with `Depends(require_permission(...))`.
5. Update `frontend/app/config/permissions.ts` if it gates UI.
