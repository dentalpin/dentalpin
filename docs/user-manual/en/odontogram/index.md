---
module: odontogram
last_verified_commit: 02474f65
---

# Odontogram

> _Scaffolded stub — replace with proper documentation when this module is next touched._

Landing page for the `odontogram` module in the end-user manual.

## Quoting a planned treatment

The first time you edit a treatment in **Diagnosis** and save it as **Planned**,
a hint explains how to quote it. Open **Clinical → Treatment plans**, choose
an editable plan and select [**Add planned treatments from the odontogram**](../treatment_plan/screens/treatment-plans_id.md).
This keeps the original chart record.

## Recording a treatment done today (walk-in visit)

For a patient who walks in and is treated the same day, without a treatment plan:

1. Open the patient's odontogram (Clinical tab) and switch on **Record as performed** in the treatment bar. It is only shown to users with `odontogram.treatments.write`.
2. Choose who did the work in the **Performed by** selector that appears next to the switch. It is pre-filled with you when you are a clinical professional and left empty otherwise; the choice stays active while the switch is on and resets when you turn it off.
3. Pick the treatment. With the switch on, the bar lists the treatments that can be performed, plus **Whole mouth** (check-up, cleaning, whole-arch items). Click a tooth, select several teeth, or click a whole-mouth item.
4. The treatment is saved as performed today with its catalog price and attributed to the chosen professional. A message confirms it. Users who can see payments also get **Go to collect**, which opens the patient's Administration > Payments tab, where the pending amount appears under "Pending to collect".

No plan is needed, and the treatment plan rule (a plan must be active to complete its treatments) is unchanged. **Existing** still means work charted for the record only: it is never charged. If the treatment is created but cannot be marked as performed, a warning says so and it stays as planned; mark it as performed from its tooth.

## Whole-mouth and arch chips

Whole-mouth and arch treatments appear as chips under the odontogram chart. Planned chips use a striped style; performed chips display a solid green style with a check icon so they stand out clearly at a glance.

Click any chip to open a popover showing the treatment name, status badge (**Planned** or **Performed**), date, and the professional who performed it (when available). Users with `odontogram.treatments.write` outside read-only, history and planning modes also see a **Delete** button that asks for confirmation. A charge booked when it was recorded as performed is removed; charges from treatment plan sessions stay. In planning mode, remove the item from the plan list.

## Screens

This module ships no Nuxt pages of its own.

## Marking a treatment performed

In the treatment edit modal, **Mark as performed** has a **Performed by**
selector, pre-filled with you when you are a professional. Choose another
professional when someone else did the work; the history then shows
"Performed by X (Recorded by Y)".

## Single odontogram (trial)

An administrator can switch on **Single odontogram (trial)** under Clinical › Diagnosis. With it on, the chart is used to note needs and record work done:

1. Pick the treatment and click the tooth (with surfaces if needed). The line is added to the patient's draft plan; if there is none, it is created with the first line.
2. **Already had it** records finished work without creating a plan.
3. Under "What the patient needs", click a line to change its surfaces, remove it, or mark it performed and choose who did it.

When the plan is ready, the dentist presses **Confirm plan** (the quote is created) and reception presses **Present quote**. **Edit amounts** and **Accepted in clinic** open the quote, where each line's price is changed and the signature is taken. **Go to payment** opens the patient's payments.

Bridges and splints are not in this view yet. The price comes from the catalogue and is edited in the budget.

## Permissions

- `odontogram.read`
- `odontogram.write`
- `odontogram.treatments.read`
- `odontogram.treatments.write`

## Technical references

- [Technical overview](../../../technical/odontogram/overview.md)
- [Permissions](../../../technical/odontogram/permissions.md)
- [Events](../../../technical/odontogram/events.md)
