---
module: recall_reminders
last_verified_commit: dc249aa
---

# recall_reminders — overview

The module queues `recall_reminder` messages via the notifications gateway.
The clinic selects a mode in **Settings → Communications → Notifications**.

## Timing

- **Send when created** is the default when `recall_mode` is absent or
  `created`. The `recall.created` handler queues the message in the
  publisher's transaction (ADR 0019) with key `recall_reminder:{recall_id}`.
- **Days before** sets `recall_mode=before_due` in
  `settings.recall_reminder`. The hourly job processes each clinic during
  its local 09:00 hour when both `enabled` and `auto_send` are on.
  `days_before` is a whole number from 1 to 60 and defaults to 14.
- Subtract the lead from `due_date` or, for a month-only recall, from the
  first day of `due_month`. Use the latest of this day, the creation day,
  and the last edit day in the clinic timezone. Any edit reopens the window.
  The job accepts that effective day and the
  seven days that follow. It excludes exact dates before today and months
  that have ended.
- Only `pending` and `contacted_no_answer` qualify, with no linked
  appointment and a patient in the same clinic who is neither archived
  nor marked do-not-contact.
- The gateway key `recall_reminder_due:{recall_id}:{due_month}` uses the
  ISO first day of the month. Moving a recall to a new month allows one
  new reminder subject to the same window. A creation notice queued or
  sent within the last 30 days suppresses the scheduled reminder.
  A skip uses a separate key, allowing a later eligible attempt.
- The job locks candidate recalls, uses a savepoint per candidate and
  commits per clinic. It calls `NotificationGateway.enqueue` with the
  normal patient and channel checks. The outbox handles delivery.

## Templates

The bundled email templates live in
`backend/templates/email/{locale}/recall_reminder.html` (en/es/fr/pt/ta).
Both modes localize the month using the patient preference or the clinic
communication language. The creation path translates the reason code
with `reason_labels.py`. Scheduled reminders omit the reason and notes.
The clinic can paste a booking URL into its own template. The standard
contact fields include `clinic_phone` and `clinic_address` (#1154).

## Data model

None. See `rr_0001`, a no-op migration on its own branch — required
only so `removable=True` has a self-contained branch to validate
against (`module_branch_is_isolated`).
