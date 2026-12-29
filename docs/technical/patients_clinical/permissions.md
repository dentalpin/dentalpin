---
module: patients_clinical
last_verified_commit: 2231c9a52
---

# Patients Clinical — permissions

Returned by `PatientsClinicalModule.get_permissions()`
(relative names; the registry namespaces them as `patients_clinical.<name>`).

| Permission | Allows | Required by |
|------------|--------|-------------|
| `patients_clinical.medical.read` | Read medical context, allergies, medications, systemic diseases, surgical history, aggregated medical history, and computed patient alerts. | `GET /api/v1/patients_clinical/patients/{patient_id}/medical-context`, `GET .../allergies`, `GET .../medications`, `GET .../systemic-diseases`, `GET .../surgical-history`, `GET .../medical-history`, `GET .../alerts` |
| `patients_clinical.medical.write` | Create, update, archive, or bulk-replace medical history records. | `PUT /api/v1/patients_clinical/patients/{patient_id}/medical-context`, `POST/PUT/DELETE .../allergies`, `POST/PUT/DELETE .../medications`, `POST/PUT/DELETE .../systemic-diseases`, `POST/PUT/DELETE .../surgical-history`, `PUT .../medical-history` |
| `patients_clinical.emergency.read` | Read a patient's emergency contact, legal guardian, derived family/suggestions, and look up existing legal guardian candidates (family and candidate lookup also require `patients.read`). | `GET /api/v1/patients_clinical/patients/{patient_id}/emergency-contact`, `GET /api/v1/patients_clinical/patients/{patient_id}/legal-guardian`, `GET /api/v1/patients_clinical/patients/{patient_id}/family` (+ `patients.read`), `GET /api/v1/patients_clinical/legal-guardian-candidates` (+ `patients.read`), `GET /api/v1/patients_clinical/legal-guardian-candidates/{source}/{source_id}` (+ `patients.read`) |
| `patients_clinical.emergency.write` | Create, update, bulk-apply, or archive a patient's emergency contact or legal guardian. | `PUT/DELETE /api/v1/patients_clinical/patients/{patient_id}/emergency-contact`, `PUT/DELETE /api/v1/patients_clinical/patients/{patient_id}/legal-guardian`, `POST /api/v1/patients_clinical/legal-guardians/apply` |

## Role assignment

See `backend/app/core/auth/permissions.py` and `PatientsClinicalModule.manifest["role_permissions"]` for the canonical role table.

## Adding a new permission

1. Add the relative name to `get_permissions()` in
   `backend/app/modules/patients_clinical/__init__.py` (or `module.py`).
2. Add the namespaced form to the relevant role(s) in
   `backend/app/core/auth/permissions.py`.
3. Add a row to the table above.
4. Annotate the endpoint(s) with `Depends(require_permission(...))`.
5. Update `frontend/app/config/permissions.ts` if it gates UI.
