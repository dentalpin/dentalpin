---
module: treatment_plan
last_verified_commit: 3da239a6
---

# Treatment Plan — permissions

Returned by `TreatmentPlanModule.get_permissions()` (relative names
— the registry namespaces them as `treatment_plan.<name>`).

| Permission | Allows | Required by |
|------------|--------|-------------|
| `treatment_plan.plans.read` | Listing the treatment plan pipeline, searching plans, reading plan details, and viewing patient treatment plans. | `GET /treatment-plans/pipeline`, `GET /treatment-plans`, `GET /treatment-plans/patient/{patient_id}`, `GET /treatment-plans/patient/{patient_id}/unplanned-treatments`, `GET /treatment-plans/{plan_id}`, `GET /settings`. |
| `treatment_plan.plans.write` | Creating and updating plans, completing or archiving plans, logging patient contact, deleting draft, pending, active and closed plans, managing planned items, instalments, and multi-session steps, and linking/syncing/generating budgets. | `POST /treatment-plans`, `PUT /treatment-plans/{plan_id}`, `PATCH /treatment-plans/{plan_id}/status`, `POST /treatment-plans/{plan_id}/reopen`, `POST /treatment-plans/{plan_id}/contact-log`, `GET /treatment-plans/{plan_id}/deletion-preview`, `DELETE /treatment-plans/{plan_id}`, `POST /treatment-plans/{plan_id}/items` (an `installment_unit_price` also needs `odontogram.treatments.price_override`), `POST /treatment-plans/{plan_id}/items/bulk`, `PUT /treatment-plans/{plan_id}/items/{item_id}`, `PUT /treatment-plans/{plan_id}/items/{item_id}/installments`, `DELETE /treatment-plans/{plan_id}/items/{item_id}`, `PATCH /treatment-plans/{plan_id}/items/reorder`, `PATCH /treatment-plans/{plan_id}/items/{item_id}/complete`, `PATCH /treatment-plans/{plan_id}/items/{item_id}/sessions/{session_id}/complete`, `PATCH /treatment-plans/{plan_id}/items/{item_id}/sessions/{session_id}/cancel`, `PUT /treatment-plans/{plan_id}/items/{item_id}/sessions/{session_id}`, `POST /treatment-plans/{plan_id}/items/{item_id}/sessions`, `DELETE /treatment-plans/{plan_id}/items/{item_id}/sessions/{session_id}`, `POST /treatment-plans/{plan_id}/link-budget`, `POST /treatment-plans/{plan_id}/sync-budget`, `POST /treatment-plans/{plan_id}/generate-budget`. |
| `treatment_plan.plans.confirm` | Confirming an accepted treatment plan with patient consent. | `POST /treatment-plans/{plan_id}/confirm`. |
| `treatment_plan.plans.close` | Closing a completed, rejected, or abandoned treatment plan. | `POST /treatment-plans/{plan_id}/close`. |
| `treatment_plan.plans.reactivate` | Reactivating a previously closed or archived treatment plan. | `POST /treatment-plans/{plan_id}/reactivate`. |

## Unified odontogram setting

The clinic toggle is available at `/api/v1/treatment_plan/settings` and managed
in the UI under **Settings › Clinical › Single odontogram**
(`/settings/clinical/unified-odontogram`, gated on `admin.clinic.write`).
The GET response and PUT body contain `unified_odontogram_enabled` as a
boolean. A missing setting reads as disabled. PUT uses the core
`admin.clinic.write` permission, as other clinic settings do.

## Linking planned odontogram treatments

Under `/api/v1/treatment_plan`, the read endpoint lists only planned,
non-deleted treatments for the current clinic and patient. Any plan item
excludes its treatment, including items on closed or deleted plans.

The bulk endpoint requires a non-empty `treatment_ids` array of unique UUIDs.
Repeated IDs in the same request fail validation (422) before any item is added.
It returns the created items in request order (201). A missing, deleted,
non-planned or mismatched treatment fails the request (400). A locked
plan or a treatment already linked to a plan returns the same 409 as a
single add. The entire batch rolls back, including sessions and draft
quote lines. Both actions use the plan permissions above.

## Role assignment

Declared in the module manifest
([`backend/app/modules/treatment_plan/__init__.py`](../../../backend/app/modules/treatment_plan/__init__.py)):

| Role          | Permissions                                                                    | Notes |
|---------------|--------------------------------------------------------------------------------|-------|
| admin         | `*`                                                                            | Full control across all treatment plan workflows. |
| dentist       | `*`                                                                            | Full clinical control to create, confirm, and manage treatment plans. |
| hygienist     | `plans.read`                                                                   | View treatment plans for clinical reference. |
| assistant     | `plans.read`, `plans.write`                                                    | View and update plans, items, and sessions chairside. |
| receptionist  | `plans.read`, `plans.write`, `plans.close`, `plans.reactivate`                 | Drives the pipeline inbox, records contact logs, closes or reactivates returning patient plans; confirmation stays with doctors. |

See `backend/app/core/auth/permissions.py` for the canonical role
table.

## Adding a new permission

1. Add the relative name to `get_permissions()` in
   `backend/app/modules/treatment_plan/__init__.py`.
2. Add it to the role mapping in `manifest.role_permissions` (same
   file) so the appropriate roles can use it on a fresh install.
3. Wire the gate on the endpoint via
   `Depends(require_permission("treatment_plan.<name>"))`.
4. Mirror in `frontend/app/config/permissions.ts` under
   `PERMISSIONS.treatment_plan.*` so the UI can call
   `usePermissions().can(PERMISSIONS.treatment_plan.<name>)`.
5. Add a row to this file with the matching endpoints.
6. Re-run `python backend/scripts/generate_catalogs.py`.
