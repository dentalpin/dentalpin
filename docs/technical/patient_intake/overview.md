---
module: patient_intake
last_verified_commit: 0000000
---

# First-visit intake backend

Reception issues a clinic- and patient-bound session with an immutable form
version. The form keeps the exact wording of the privacy notice, questionnaire
and four communication choices in the selected locale. Known minors need a
verified representative. Reception records the representative's verified name
and capacity.

The internal signed-submission handoff stages answers for staff review.
Reception applies selected administrative fields and validates the signed
destinations. A clinician applies selected context fields and adds reviewed
list entries. Unknown or unanswered fields preserve existing data. Duplicate
active entries and conflicting changes require staff resolution.

## Tablet link

`POST /intakes/request` issues a 30-minute, single-use link (URL and QR) for a
patient who already has a record. Only the SHA-256 of the token is stored. The
public page calls `GET /public/intakes/current` and
`POST /public/intakes/current/submit` with the token in the Authorization header.
Under 18 the link needs a representative verified by reception. The answers
(contact, health, signature) are staged in the submission and reach the record
only through the staff reviews below. This flow does not collect communication
choices.

## Consent

The intake workflow writes `patient_intake:` purposes to the GDPR ledger as
`managed` entries (the staff consent endpoint refuses further manual entries for
them) in the same transaction as the delivery projection and cancellation of pending
messages. Provenance links the ledger to the signed submission and immutable
form, with attribution. The time of signing differs from the time of review.
An older form cannot override a newer recorded consent decision. Delivery
already in progress may have left the system.

Issuing, expiry, discard, signing alone and review without applying choices leave
notification preferences unchanged. Applying signed choices during administrative
review enrolls the patient in verified consent in the same transaction.

Enrolled patients require verified contact bindings for email, WhatsApp and
SMS, and affirmative purpose consent for appointment reminders. Other
channels are outside this consent policy and are blocked for enrolled patients. Clinic
adapter selection, notification preferences and `do_not_contact` still apply.
The bindings are plain SHA-256 digests of the normalized destination, scoped to
the patient. They involve no secret, so rotating `SECRET_KEY` does not affect
delivery. A destination change requires renewed verification. The default form enables
WhatsApp and email with SMS disabled. Clinics use existing notification settings
to select the manual WhatsApp adapter.

## Optional repair after the pre-#1524 issue bug

Before #1524, issuing an intake could enroll a patient with an empty
projection and disable channels and appointment reminders. Updating the code
does not repair existing rows. **An empty projection is not proof of this
bug:** it may represent real refusals or withdrawals. Expired and discarded
staging can be purged, so missing intake history is not proof either.

For installations that used intake before #1524, an operator may investigate
individual patients against a trusted backup and consent history, and have an
authorized staff member confirm the intended state. Do not run a bulk reset.
Only after the affected patient is positively identified, during a maintenance
window with intake/consent writes stopped and a verified backup available, the
following optional PostgreSQL statement removes the empty verified projection
for that **one** clinic and patient. Supply the two UUID values as psql
variables `clinic_id` and `patient_id`; it changes nothing if an applied
administrative review or any managed intake consent event remains. These
checks cannot establish intent or compensate for missing history.

```sql
BEGIN;
UPDATE notification_preferences AS p
SET verified_consents = NULL
WHERE p.clinic_id = :'clinic_id'::uuid
  AND p.patient_id = :'patient_id'::uuid
  AND p.verified_consents = '{}'::jsonb
  AND NOT EXISTS (
    SELECT 1 FROM patient_intake_submissions AS i
    WHERE i.clinic_id = p.clinic_id AND i.patient_id = p.patient_id
      AND i.administrative_review @> '{"applied_choices": true}'::jsonb
  )
  AND NOT EXISTS (
    SELECT 1 FROM patient_consents AS c
    WHERE c.clinic_id = p.clinic_id AND c.patient_id = p.patient_id
      AND c.managed AND c.purpose LIKE 'patient_intake:%'
  )
RETURNING p.id, p.clinic_id, p.patient_id;
-- Inspect the returned row before choosing COMMIT; use ROLLBACK otherwise.
```

`NULL` restores the legacy consent gate, including for channels outside the
verified projection. It does **not** restore previous channel flags, reminder
preferences, opt-in timestamps, or skipped messages. Restore only settings
confirmed from trustworthy records and valid consent through the appropriate
staff workflow; never turn channels on automatically. Review the result before
committing, and do not retry already skipped messages automatically.

## Evidence and retention

The follow-up based on #906 adds the public tablet page, trusted signature and
separately authorized clinical and communication PDFs. Configuration defaults
to clinical retention of at least five years, communications retention while
active plus three years, discarded staging for 30 days, and unsigned sessions
for 24 hours. This backend implements the staging cleanup. PDF retention is
applied by the follow-up.
