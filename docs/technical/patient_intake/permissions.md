---
module: patient_intake
last_verified_commit: 0000000
---

# Intake permissions

Routes are mounted under `/api/v1/patient_intake`.

| Permission | Endpoints | Default grant |
|---|---|---|
| `patient_intake.configure` | `POST /forms`, `POST /forms/default`, `GET /forms/default-suggestion`, `PUT /retention` | Administrator |
| `patient_intake.issue` | `GET /forms`, `POST /intakes`, `POST /intakes/request` | Reception |
| `patient_intake.review_admin` | `GET /pending/admin`, `GET /patients/{patient_id}/pending/admin`, `GET /intakes/{intake_id}/admin`, `POST /intakes/{intake_id}/admin`, `POST /intakes/{intake_id}/discard` | Reception |
| `patient_intake.review_clinical` | `GET /pending/clinical`, `GET /patients/{patient_id}/pending/clinical`, `GET /intakes/{intake_id}/clinical`, `POST /intakes/{intake_id}/clinical`, `POST /intakes/{intake_id}/discard-clinical` | Dentist |
| `patient_intake.withdraw` | `POST /patients/{patient_id}/consents/{purpose}/withdraw` | Reception |

The tablet patient endpoints `GET /public/intakes/current` and `POST /public/intakes/current/submit` take no staff permission: they are authorized by the single-use link token (Authorization header; only its hash is stored) and are rate limited. Nothing reaches the patient record until staff review.

Administrators have the module wildcard. Administrative application also
requires `patients.write` and `gdpr.consents.write`. Clinical reads require
`patients_clinical.medical.read` and application requires
`patients_clinical.medical.write`. Withdrawal requires `gdpr.consents.write`.
Detail reads use the patient access log.
