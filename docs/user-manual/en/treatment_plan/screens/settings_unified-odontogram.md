---
module: treatment_plan
screen: settings-unified-odontogram
route: /settings/clinical/unified-odontogram
related_endpoints:
  - GET /api/v1/treatment_plan/settings
  - PUT /api/v1/treatment_plan/settings
related_permissions:
  - treatment_plan.plans.read
  - admin.clinic.write
related_paths:
  - backend/app/modules/treatment_plan/frontend/components/settings/UnifiedOdontogramSettingsPage.vue
  - backend/app/modules/treatment_plan/frontend/plugins/settings.client.ts
  - backend/app/modules/treatment_plan/router.py
last_verified_commit: 9d65f70c
---

# Single odontogram (settings)

Clinic-level opt-in for the single odontogram in the patient clinical record.
Off by default.

## What changes

- **Patient › Clinical › Diagnosis** renders the unified odontogram instead of
  the classic Diagnosis view for every user with `treatment_plan.plans.read`.
- Treatments noted as needed go straight into the patient's draft plan and are
  confirmed to generate the quote.
- Existing work and diagnostic findings remain separate from the plan and
  quote.
- Turning the option off immediately restores the classic Diagnosis view
  without losing any data.
- Bridges and splints are not available in this view yet.

## Enable or disable

> Requires `admin.clinic.write`.

1. Open **Settings › Clinical › Single odontogram**.
2. Review the summary of changes.
3. Toggle **Enable single odontogram for this clinic**. The setting is saved
   immediately for the active clinic.

## Related screens

- [Odontogram manual](../../odontogram/index.md) — clinical workflow for both
  the classic and single odontogram.
- [Plans inbox](./treatment-plans.md) — manage and follow up on treatment
  plans.
