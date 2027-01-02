---
module: agenda
screen: day-sheet
route: /appointments/day-sheet
related_endpoints:
  - GET /api/v1/agenda/day-sheet
  - GET /api/v1/agenda/day-sheet.pdf
  - GET /api/v1/agenda/day-sheet/fields
related_permissions:
  - agenda.appointments.read
  - clinical_notes.notes.read
  - odontogram.read
  - orthodontics.cases.read
related_paths:
  - backend/app/modules/agenda/frontend/pages/appointments/day-sheet.vue
  - backend/app/modules/agenda/day_sheet.py
  - backend/app/modules/agenda/day_sheet_pdf.py
  - backend/app/modules/agenda/router.py
last_verified_commit: 1eaf1b86
---

# Daily sheet

A printable sheet with the appointments of one professional for one day, to hand over before the clinic day starts. Open it from **Daily sheet** in the agenda header.

## How to use it

1. Pick the **professional** (or *All*, one sheet per professional) and the **day**; the arrows move one day.
2. Choose the **content**: *Agenda only* (time, patient, scheduled treatment) or *Preparation*, or tick the blocks one by one: scheduled treatment (ticked by default, untick it to leave the column out), appointment notes, last treatment, orthodontic instalment.
3. Check the preview and press **Print / save PDF**.

## What each block shows

- **Appointment notes** — only the clinical notes attached to that appointment (up to 2, shortened). Treatment and patient notes are never printed.
- **Last treatment** — the last performed treatments from a previous day (up to 3). Marked with * when the record was imported, so the data is approximate.
- **Orthodontic instalment** — e.g. *9 of 18 done (the 10th is due)*, only when the orthodontic case is linked to its plan line.

A block is disabled, with the reason, when your role lacks its permission. Cancelled appointments are left out and gaps of 15 minutes or more are shown.

## Header

The sheet is not an invoice: the header carries only the clinic logo (or its name when there is no logo), with the professional and the day. No tax, address or contact data, and the room is not printed.

## Privacy

The sheet holds health data: every page carries a **Confidential** notice and the closing block states who printed it and when. When the *Activity log* module is installed, each print is also recorded there (who, day, professional and blocks; no patient data).
