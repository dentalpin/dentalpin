---
module: odontogram
screen: reassign-performer
route: /odontogram/reassign-performer
related_endpoints:
  - GET /api/v1/odontogram/performed-treatments
  - PATCH /api/v1/odontogram/treatments/{treatment_id}/performer
  - POST /api/v1/odontogram/treatments/reassign-performer
related_permissions:
  - clinical.performer.reassign
related_paths:
  - backend/app/modules/odontogram/frontend/pages/odontogram/reassign-performer.vue
  - backend/app/modules/odontogram/frontend/components/odontogram/TreatmentEditModal.vue
last_verified_commit: acdbe92a
---

# Reassign professional on performed treatments

Screen for reviewing and correcting the professional assigned to performed treatments and individual plan sessions. Only users holding `clinical.performer.reassign` (granted to **Admin** by default) can access it.

## Filters and table

Each row represents one production ledger entry (one per session for multi-session or orthodontic plans, and one row for single-shot treatments):

- **Current professional**: defaults to *Non-professionals / Unassigned*, and also supports *Unassigned*, *All*, or any active professional.
- **From / To**: filters by clinic-local performance date.
- **Suggestion (same-day appointment)**: displays the professional of the patient's single non-cancelled appointment on that clinic day; shows `—` if there were none or more than one.

## Applying changes

DentalPin never assigns a professional automatically:

1. Select the rows you want to update.
2. Click **Apply suggestions** to assign each checked row that has a suggestion (rows without a suggestion stay untouched), or pick a professional manually and click **Assign professional**.
3. Confirm the count in the dialog. Each batch is all-or-nothing (up to 200 rows), updates the earned ledger and the By-professional report, and records an entry on each patient's timeline.

![Bulk reassignment list with same-day appointment suggestions](../../../../screenshots/odontogram/reasignar-profesional.png)
