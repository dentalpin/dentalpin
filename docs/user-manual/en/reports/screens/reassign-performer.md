---
module: reports
screen: reassign-performer
route: /reports/reassign-performer
related_endpoints:
  - GET /api/v1/reports/performed-treatments
  - POST /api/v1/reports/treatments/reassign-performer
related_permissions:
  - reports.production.reassign_performer
related_paths:
  - backend/app/modules/reports/frontend/pages/reports/reassign-performer.vue
last_verified_commit: 0000000
---

# Reassign professional on performed treatments

Screen for reviewing and correcting the professional assigned to performed treatments and individual plan sessions. Only users holding `reports.production.reassign_performer` (granted to **Admin** by default) can access it.

Open **Reports** and choose the **Reassign professional** chip under the header.

## Filters and table

Each row represents one production ledger entry (one per session for multi-session or orthodontic plans, and one row for single-shot treatments):

- **Current professional**: defaults to *Non-professionals / Unassigned*, and also supports *Unassigned*, *All*, or any active professional.
- **Patient** lets you search by name with patient read access.
- **From / To**: filters by clinic-local performance date.
- **Suggestion (same-day appointment)**: displays the professional of the patient's single non-cancelled appointment on that clinic day; shows `—` if there were none or more than one.

## Applying changes

DentalPin never assigns a professional automatically:

1. Select the rows you want to update.
2. Click **Apply suggestions** to assign each checked row that has a suggestion (rows without a suggestion stay untouched), or pick a professional manually and click **Assign professional**.
3. Confirm the count in the dialog. Each batch is all-or-nothing (up to 200 rows), updates the earned ledger and the By-professional report, and records an entry on each patient's timeline.

Correcting a session changes only that entry. Correcting a treatment updates the treatment and its standalone entry. Amounts are preserved.

![Two selected rows with different appointment suggestions](../../../../screenshots/reports/reassign-performer-en.png)
