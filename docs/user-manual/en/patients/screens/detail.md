---
module: patients
screen: detail
route: /patients/[id]
related_endpoints:
  - DELETE /api/v1/patients_clinical/patients/{patient_id}/legal-guardian
  - PUT /api/v1/patients_clinical/patients/{patient_id}/legal-guardian
  - GET /api/v1/patients_clinical/patients/{patient_id}/legal-guardian
  - GET /api/v1/patients/{patient_id}
  - PUT /api/v1/patients/{patient_id}
  - DELETE /api/v1/patients/{patient_id}
  - GET /api/v1/patients/{patient_id}/extended
  - PUT /api/v1/patients/{patient_id}/extended
  - GET /api/v1/periodontogram/patients/{patient_id}/snapshots
  - GET /api/v1/periodontogram/patients/{patient_id}/timeline
  - GET /api/v1/periodontogram/patients/{patient_id}/draft
  - POST /api/v1/periodontogram/patients/{patient_id}/draft
  - GET /api/v1/periodontogram/snapshots/{snapshot_id}
  - GET /api/v1/periodontogram/snapshots/{snapshot_id}/indices
  - PATCH /api/v1/periodontogram/snapshots/{snapshot_id}/teeth/{tooth_number}
  - PATCH /api/v1/periodontogram/snapshots/{snapshot_id}/teeth/{tn}/sites/{site_code}
  - POST /api/v1/periodontogram/snapshots/{snapshot_id}/close
  - DELETE /api/v1/periodontogram/snapshots/{snapshot_id}
  - GET /api/v1/notifications/messages/{message_id}
  - POST /api/v1/odontogram/patients/{patient_id}/treatments/price-preview
  - POST /api/v1/odontogram/patients/{patient_id}/treatments
  - DELETE /api/v1/odontogram/treatments/{treatment_id}
  - GET /api/v1/patients_clinical/legal-guardian-candidates
  - GET /api/v1/patients_clinical/legal-guardian-candidates/{source}/{source_id}
  - POST /api/v1/patients_clinical/legal-guardians/apply
  - GET /api/v1/patients_clinical/patients/{patient_id}/family
  - POST /api/v1/patient_relationships/relationships/family
related_permissions:
  - patients.read
  - patients.write
  - gdpr.access_log.read
  - periodontogram.read
  - periodontogram.write
  - patients_clinical.medical.read
  - patients_clinical.emergency.read
  - patients_clinical.emergency.write
  - notifications.logs.read
  - odontogram.treatments.write
  - odontogram.treatments.price_override
related_paths:
  - backend/app/modules/patients/frontend/components/patient/PatientSectionEditModal.vue
  - backend/app/modules/patients/router.py
  - backend/app/modules/patients/frontend/pages/patients/[id].vue
  - backend/app/modules/patients_clinical/router.py
  - backend/app/modules/patients_clinical/frontend/components/patient/LegalGuardianForm.vue
  - backend/app/modules/patients_clinical/frontend/components/patient/FamilyWindowModal.vue
  - backend/app/modules/patient_relationships/router.py
  - backend/app/modules/periodontogram/frontend/components/PeriodontogramView.vue
  - backend/app/modules/periodontogram/frontend/components/PeriodontogramChart.vue
  - backend/app/modules/periodontogram/router.py
  - backend/app/modules/patient_timeline/frontend/components/patient/PatientTimeline.vue
  - backend/app/modules/notifications/frontend/components/timeline/CommunicationMessageDetail.vue
  - backend/app/modules/notifications/message_detail.py
  - backend/app/modules/treatment_plan/frontend/components/clinical/UnifiedOdontogramView.vue
  - backend/app/modules/treatment_plan/frontend/composables/useUnifiedOdontogram.ts
last_verified_commit: e30edb810
screenshots:
  - patients/document-type-after.png
  - treatment_plan/06-suelto-planned.png
  - treatment_plan/07-confirmacion-quitar.png
  - treatment_plan/08-lista-sueltos.png
  - odontogram/confirmar-tratamiento-realizado.png
---

# Patient detail

Dashboard-style patient view. A persistent header carries identity,
critical allergy chips and quick actions; below it sits a tab strip.
The default **Summary** tab is a modular dashboard where each block
is contributed by a different module (plans, agenda, payments,
dental chart, medical history). Every block is also a deep link —
one click reaches the detail.

**Edit → Demographics** also edits the patient's **Address** (street, city, postal code, province and country), the one shown on the *Contact* card. Invoices use it while the billing address is empty.

On the **Info** tab, the *Personal info* and *Contact* cards always show gender, document, profession, workplace, notes and address; a missing value appears as an em dash (—), so incomplete records are easy to spot and fix with **Edit**.

In **Edit → Demographics**, open **Document type** to see the full options, even when no document type has been selected yet.

In **Edit → Legal guardian**, users who can edit legal guardians and read patients can use the **Search registered guardian** box (by name, ID number, or phone, keyboard-accessible). Results mask the ID number and deduplicate active patients against guardians already entered on other records. Selecting a candidate copies name, ID number, phone, email, and address without changing the relationship or saving automatically; if fields already contain data, it asks for confirmation before replacing them. When there are no results, you can enter details manually as before.

## Legal guardian

In a minor’s record, go to **Contact** and select **Add legal guardian**. Search by name, ID number or phone, or select **Add new guardian**. If the search returns no matches, the action can fill in the field it recognizes. For an ambiguous number, enter the details yourself.

Enter the full name and phone number. If the selected contact has no phone number, add one before saving. A missing DNI letter is a warning. Correct any errors shown next to the fields. Select the help text above **Save** to go to the first field that needs attention.

To edit a registered guardian, use the pencil on the guardian card. **Choose another** opens the search and keeps the draft. Confirm replacement to copy another contact. Saving an empty or unchanged form closes it. To remove the guardian, select **Remove guardian** and confirm.

### Invoice the legal guardian

In **Info → Administration**, open **Edit** and choose **Use guardian details** when a guardian is present. If billing details are empty, the card also offers a link. The copy is not saved until you press **Save**. If billing details already exist, review the comparison and confirm replacement; the old fields are cleared to avoid mixing recipients.

The guardian needs a tax ID; if it is missing, open **Edit legal guardian** and add it. Their address is copied into the street line: review the city and postal code, or use the patient's if they share a home. If the guardian has no address, the patient's address is used; if they have no email, the patient's email is used if available. Previously issued invoices do not change. Later guardian edits do not update billing details automatically.

## Family window

From a child's record — via the **Family** button in the *Legal guardian* card or the **Family** item in the header **Actions** menu — reception can assign one legal guardian to up to 10 siblings at once and, when the **Relationships** module is installed, create sibling-to-sibling and parent-to-child links in a single guided flow:

1. **Adult**: search existing patients or guardians (prefilled when the current record already has a guardian) or enter a new adult. Non-patient adults can be copied as legal guardians only.
2. **Children**: the current record is pre-selected; add more children by searching or from **Possible siblings (suggestions)** (same guardian ID, phone, or address — never auto-selected). Each child shows their guardian status; records with a different guardian are locked and never overwritten. Users with patient-creation permission can also use **+ New child** (prefilling surname and contact details only, never ID number, medical data, notes, or consents) with a duplicate check before saving.
3. **Options**: choose the guardian relationship and, when **Relationships** is installed and writable, toggle sibling links, parent links (when the adult is a patient), per-child sibling exclusions, and optional notes.
4. **Summary & result**: shows exact counts before saving, runs guardian apply and relationship creation as two idempotent steps with independent retry, and displays per-child results.

In the odontogram, **Record as performed** shows the professional and price after selecting the teeth or surfaces.

## Loose treatments in the single odontogram

In **Clinical › Diagnosis**, selecting a treatment under **Noted without a plan**
or **Already had it** shows “This treatment is not in any plan.” Planned treatments
without a budget item offer **Mark as performed** and **Remove**. Remove asks for
confirmation to delete the treatment from the odontogram, with **Cancel** focused
by default. Confirming refreshes the chart and clears the selection.
Existing or performed treatments do not offer Remove. Confirmed plan lines keep
their current note and only allow marking the treatment as performed.

The empty message stays hidden while loose planned or existing treatments are listed,
even when there are no plan lines.

![Loose planned treatment](../../../../screenshots/treatment_plan/06-suelto-planned.png)

![Confirmation to remove from the odontogram](../../../../screenshots/treatment_plan/07-confirmacion-quitar.png)

![Loose treatments without an empty message](../../../../screenshots/treatment_plan/08-lista-sueltos.png)

## Access log

With the GDPR module and `gdpr.access_log.read`, the **Access log** tab
shows who accessed this record and when. Use its date range and CSV export
to review the recorded activity. See the [access log guide](../../gdpr/screens/access-log.md).

## Layout

- **Sticky header** — avatar, name, age, ID, contact, critical
  allergy chips (allergy, pregnancy, anticoagulant…) and *Edit* +
  *Actions ▾* buttons (Appointment, Collect, Note, Archive). Stays
  visible while scrolling and across tabs. The browser tab title shows
  the patient's first name and the initial of the first surname (e.g.
  `María G. · DentalPin`) so multiple open records can be told apart
  without storing full surnames in browser history; while loading or on
  error it shows `Patients · DentalPin`.
- **Summary (dashboard)** — smart-cards contributed by each owning
  module via the `patient.summary.cards` slot:
  - **Active plan** *(treatment_plan)* — title, progress bar, n/m
    treatments. Click → plan detail.
  - **Next appointment** *(agenda)* — day/time/professional.
    Click → appointment.
  - **Last visit** *(agenda)* — the latest completed appointment or
    non-deleted performed treatment dated no later than now. Shows the
    professional; appointments also show the time and link to the agenda,
    while treatments link to the Clinical tab. Notes, incomplete appointments
    and planned treatments do not count. With no visits, offers to book one.
  - **Balance** *(payments)* — debt / on-account / paid. Click →
    Administration → Payments.
  - **Diagnoses** *(odontogram)* — untreated findings count and up
    to three of them with their teeth and surfaces (e.g. «Corona #16»).
    Click → dental chart in diagnosis mode.
  - **Medical history** *(patients_clinical)* — allergies, systemic
    diseases, medication. Click → edit history. If someone else
    changes it while you edit, your save is refused: close the form,
    open it again and re-enter your changes.
  - **Quick actions** *(patients)* — Appointment, Budget, Document
    and the `patient.summary.actions` slot for sibling modules
    (recalls *Set recall*, notifications, etc.).
- **Tabs** — Info, Clinical, Administration, Gallery, History. In
  Clinical and Administration the sub-nav is a pill-bar exposing all
  modes upfront (Diagnosis · Plans · Appointments · History /
  Budgets · Billing · Payments · Documents).
- **Gallery** — shows the newest 60 photos; *Load more* below the grid
  adds the next 60 until every photo is shown. The lightbox and the
  before/after picker work over every photo loaded. Changing the
  category starts again from the newest 60.
- **Mobile** — header condenses, cards stack to a single column and
  a sticky bottom bar surfaces the three core actions
  (Appointment · Collect · Note).

<a id="periodontogram"></a>

## Periodontogram (diagnosis sub-view)

> Requires `periodontogram.read`. Optional module — activate it from
> *Admin → Modules → Periodontogram → Install*.

The **Periodontogram** sub-tab lives inside *Clinical → Diagnosis*,
next to the odontogram. It bundles the timeline slider, the indices
banner, and the SEPA-style chart for both arches. In-app help links
land here via the `#periodontogram` anchor.

### At a glance

```
┌────────────────────────────────────────────────────────────────────┐
│ [Amber banner — only when viewing a past snapshot] .............. │
│                                                                    │
│ [Date slider]──●──────●──●─────────[Now]                           │
│                                                                    │
│ ┌────────────────────────────────────────────────────────────────┐ │
│ │ [Pill] Draft / Closed · 23 Mar 2026                            │ │
│ │ BoP 18%  ·  PI 12%  ·  CAL 1.8mm  ·  Pockets ≥5mm: 3           │ │
│ └────────────────────────────────────────────────────────────────┘ │
│                                                                    │
│ UPPER                                                              │
│  ┌──────────────────────────────────────────────────────────────┐ │
│  │  SEPA table (9 rows × 16 teeth)                               │ │
│  │  Teeth — buccal face                                          │ │
│  │  Teeth — palatal face (vertical flip)                         │ │
│  └──────────────────────────────────────────────────────────────┘ │
│                                                                    │
│ LOWER                                                              │
│  ┌──────────────────────────────────────────────────────────────┐ │
│  │  Teeth — lingual face (vertical flip)                         │ │
│  │  Teeth — buccal face                                          │ │
│  │  SEPA table                                                   │ │
│  └──────────────────────────────────────────────────────────────┘ │
│                                                                    │
│ [Sticky bottom bar — drafts only]                                  │
│  [⏳ Saved]      [Discard draft]    [Close session ✓]              │
└────────────────────────────────────────────────────────────────────┘
```

### Empty state

If the patient has no snapshots and no active draft, the sub-tab
shows a card with a **Start exam** button. Clicking it creates a
pre-filled draft and loads the full view.

### Cell-level editing

1. **Site (probing, margin, bleeding, plaque, suppuration).** Click
   any dot on a tooth or any sub-cell on the *Bleeding / Plaque /
   Gingival margin / Probing* rows. A modal opens with five fields.
2. **Tooth (mobility, prognosis, furcation, keratinized gingiva).**
   Click on the matching row for the tooth. A modal opens with the
   per-tooth fields. Furcation rows only appear for molars.

Edits autosave after a 600 ms debounce window. The indicator at the
bottom-left of the chart shows the state: *Saving…* / *Pending
changes* / *Saved*.

### Visual heatmap

Probing depth colours each dot:

| Probing | Colour |
|---------|--------|
| 0–3 mm | Green |
| 4 mm | Yellow |
| 5–6 mm | Orange |
| ≥ 7 mm | Red |

Bleeding and plaque add small overlay markers on the dot (red and
blue respectively).

### History

The top slider is the same component used by the odontogram: each
node is a closed snapshot. Selecting a past date raises an amber
banner and disables every input. *Return to current* reloads the
most recent snapshot or the active draft.

### Close session

From the sticky bottom bar, *Close session* opens a confirmation
modal with an optional clinical note field. On confirm:

1. Pending in-flight edits are flushed to the backend.
2. The SEPA indices are computed and frozen on the snapshot.
3. The snapshot status flips to `closed`, the slider gains a new
   node, and every input becomes read-only.

### Discard draft

*Discard draft* deletes every value entered into the active draft.
It is not reversible — the modal warns before confirming.

## Editing identity

> Requires `patients.write`.

1. Click the pencil icon in the summary hero, or the **Edit** button on
   the *Identity* sub-tab.
2. Update name, contact, ID document, demographics. Extended demographics
   live behind the *Identity → Extended* tab and are persisted via the
   `/extended` endpoint.
3. **Save** publishes a `patient.updated` event with the changed fields,
   so dependents (recalls, notifications, …) can react.

## Archiving a patient

> Requires `patients.write`. Patients are **never** hard-deleted.

1. Open the **⋮ More** menu in the summary hero.
2. Click **Archive patient**.
3. Confirm. The patient's `status` flips to `archived`, the row is
   hidden from default lists, and a `patient.archived` event is
   published.
4. To restore, run an SQL update on the `status` column — there is no
   in-app un-archive flow yet.

## Payments tab — "Pending to charge"

The **Administration → Payments** tab shows the patient ledger
(total paid, debt, on-account balance) and, when there is real debt,
a **Pending to charge** card at the top.

- The card lists the recently completed sessions that net payments
  haven't covered yet (FIFO).
- Total equals `clinic_receivable = earned − net_paid`.
- The **Collect X €** button opens the payment modal with the amount
  pre-filled; reception picks the method and the **Apply to** target
  (an open quote or *on account*) and confirms. On-account money
  touches neither invoices nor quotes; the modal says so.
- After the payment is recorded, the card disappears (or shrinks)
  depending on how much was collected.
- Each payment in the timeline shows the payment method in your language.
- Each payment in the timeline has a row menu: **Assign to quote…**
  (moves an on-account deposit to the chosen quote and, if it has
  issued invoices, applies it) and **Refund**. The menu shows only the
  actions your role allows.

Imported invoices marked **Historical** remain visible in the billing section of the patient record. They add no pending amount and do not change the patient ledger.

The record's invoice table sorts by any column header (Number, Date, Status, Total, Pending); clicking again reverses the order. The newest invoices come first by default, and the order applies across every page, not just the visible one.

## Budgets tab

**Administration → Budgets** lists the patient's quotes. Quotes generated
from a treatment plan carry a "Linked to plan `<plan number>`" tag next to
their date, so reception can tell a plan quote from a standalone one.

## "Do not contact"

The `do_not_contact` flag is the operational opt-out. When enabled:

- Recalls module excludes the patient from any recall queue.
- Future outreach modules (email, SMS) MUST honour the flag.
- The patient still appears in the list and can be opened normally —
  they just won't be pestered automatically.

## Notification preferences

The summary card carries per-patient channel preferences: preferred
channel (email, WhatsApp or SMS), an SMS opt-in toggle (SMS sends only
when enabled), and the UI language. `do_not_contact` overrides
everything.

Below the channels, one switch per message type (appointment reminder,
quote sent, invoice sent, recall reminder…). Turning a type off blocks it
on every channel, manual sends from staff included; the clinic-wide
on/off for each type stays in notification settings.

When the clinic's WhatsApp adapter requires explicit consent, the
notification preferences show a **WhatsApp consent** switch to staff
who can edit preferences. Turn it on after recording the patient's
permission. Turning it off, disabling WhatsApp or setting **Do not
contact** cancels WhatsApp messages awaiting manual delivery. Messages
already sent stay in the conversation history.

A manual draft uses the configured message template unless staff
provided their own text. Staff-provided text is kept as written. An
adapter that supports manual drafts may also disable replies from the
conversation screen.

## Opening a message from the activity timeline

The activity timeline lists every email and WhatsApp the clinic sent to the
patient ("Email sent: appointment_confirmation") and every reply received.
Click one of these entries to open a panel on the right with:

- the channel, recipient, template and subject;
- the status: sent, delivered, read, failed (with the error and the number of
  attempts) or skipped (with the reason it was not sent);
- when it was created, sent, delivered and read, and who or what triggered it;
- the message content.

When a send fails, the system tries again a few times. The timeline shows
one "failed" entry for the message, however many attempts failed, and a
"sent" entry after it if a later attempt went through. Either entry opens the
same panel, which shows the message's current status.

Messages that were typed by hand or received from the patient show their
exact text. For messages sent from a template, the system does not keep a
copy of what went out, so the content is rebuilt from the template and the
data stored with the message and labelled **Content regenerated from the
template**. It can differ from what the patient received if the template or the
clinic's email design changed afterwards. If the template no longer exists,
or the data was erased at the patient's request, the panel says so instead of
showing content.

HTML emails are shown in an isolated frame: links and images do not load.
Only users with the `notifications.logs.read` permission (administrators by
default) can open these entries; for everyone else they are not clickable.

## Groups

The **Groups** card lists the clinic-local tags assigned to the
patient (e.g. *vip*, *recall-risk*). With
`patient_segments.write` you can assign existing groups, create new
ones inline, or remove them. Groups are labels only — no points, no
expiry.

## Permissions

| You see / can do | Permission |
|------------------|-----------|
| View the detail | `patients.read` |
| Edit identity / extended | `patients.write` |
| Archive | `patients.write` |
| Allergy chips in the header, medical history card and Info tab medical snapshot | `patients_clinical.medical.read` |
| Sibling-module actions (recalls, notifications, …) | The sibling module's permissions. |

## Troubleshooting

- **Edit and Archive buttons are hidden.** Your role lacks
  `patients.write`. An admin can grant it via *Settings → Users → Roles*.
- **A tab I expected isn't there.** That tab is contributed by a
  sibling module (e.g. *Treatment plans*). Make sure that module is
  installed and you have its read permission.

The contact section can show and edit additional labelled phone numbers. Emergency contacts remain separate.

## Billing address

Leave the entire billing address blank to use the patient’s address. Entering even one line replaces the whole address and hides the suggested values.
