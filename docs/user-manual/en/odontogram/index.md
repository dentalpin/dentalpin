---
module: odontogram
last_verified_commit: f0bf8b93
---

# Odontogram

> _Scaffolded stub — replace with proper documentation when this module is next touched._

Landing page for the `odontogram` module in the end-user manual.

## Quoting a planned treatment

The first time you edit a treatment in **Diagnosis** and save it as **Planned**,
a hint explains how to quote it. Open **Clinical → Treatment plans**, choose
an editable plan and select [**Add planned treatments from the odontogram**](../treatment_plan/screens/treatment-plans_id.md).
This keeps the original chart record.

## Record a performed treatment

1. Open **Clinical** in the patient file and switch on **Record as performed** in the odontogram.
2. Choose the treatment and select the tooth, surfaces or bridge teeth. For whole-mouth and arch treatments, choose the treatment and its scope.
3. Check **Performed by** and **Total price** in the confirmation. DentalPin suggests today's appointment professional when it can identify the visit (or the logged-in user when they are a clinical professional; reception is never defaulted). If you manually pick another active professional and confirm, it is remembered in memory for the same patient visit and cleared when switching patients, turning off **Record as performed**, or leaving the patient chart. You can change the catalog amount if you have `odontogram.treatments.price_override`.
4. Click **Record** (or press **Enter** when ready and the professional dropdown is closed; **Esc** cancels). If you have access to Payments, **Go to collect** opens the patient’s pending charges.

You can cancel before saving. Work recorded as **Existing** is charted history.

![Confirmation for a performed treatment on one tooth](../../../screenshots/odontogram/confirmar-tratamiento-realizado.png)

## Whole-mouth and arch chips

Whole-mouth and arch treatments appear as chips under the odontogram chart. Planned chips use a striped style; performed chips display a solid green style with a check icon so they stand out clearly at a glance.

Click any chip to open a popover showing the treatment name, status badge (**Planned** or **Performed**), date, and the professional who performed it (when available). Users with `odontogram.treatments.write` outside read-only, history and planning modes also see a **Delete** button that asks for confirmation. A charge booked when it was recorded as performed is removed; charges from treatment plan sessions stay. In planning mode, remove the item from the plan list.

## Screens

- [Reassign professional on performed treatments](./screens/reassign-performer.md) (`/odontogram/reassign-performer`)

## Changing the professional on a performed treatment

In the edit modal of a performed treatment, users with the `clinical.performer.reassign` permission see a **Change professional** button to reassign an active clinician without modifying amounts or invoices. For bulk corrections and per-session plan entries, use the [Reassign professional](./screens/reassign-performer.md) screen.

## Marking a treatment performed

In the treatment edit modal, **Mark as performed** has a **Performed by**
selector, pre-filled with you when you are a professional. Choose another
professional when someone else did the work; the history then shows
"Performed by X (Recorded by Y)".

## Permissions

- `odontogram.read`
- `odontogram.write`
- `odontogram.treatments.read`
- `odontogram.treatments.write`
- `odontogram.treatments.price_override`

## Technical references

- [Technical overview](../../../technical/odontogram/overview.md)
- [Permissions](../../../technical/odontogram/permissions.md)
- [Events](../../../technical/odontogram/events.md)
