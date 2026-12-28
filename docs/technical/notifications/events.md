---
module: notifications
last_verified_commit: 4c541872
---

# Notifications — events

> _Scaffolded stub — replace with proper documentation when this module is next touched._

Per-module slice of [`docs/events-catalog.md`](../../events-catalog.md)
(auto-generated). Update both files when adding or removing events.

## Published

Published by the gateway (`gateway.py`) across the outbox lifecycle:

| Event | When |
|-------|------|
| `notification.queued` | A message is enqueued for delivery. |
| `notification.sent` | An adapter delivered the message. |
| `notification.failed` | A send attempt failed (will retry until `max_attempts`). |
| `notification.delivered` | Vendor webhook reports delivered/read. |
| `notification.reply_received` | Inbound reply logged (vendor webhook, Phase 2). |
| `email.sent` / `email.failed` | **Legacy, dual-published** for `channel=email` only, one release, so `patient_timeline` keeps working. |

## Subscribed

All seven are **transactional** (ADR 0019): they queue a `CommunicationMessage`
on the publisher's session inside a savepoint, and the outbox tick does the
sending. A rolled-back request queues nothing (issue #183).

GDPR erasure is not an event subscription: the module exposes a
`NotificationsErasureContributor` (`erasure.py`), pulled by `gdpr` inside
the erasure transaction (ADR 0038, #546).

| Event | Handler | Effect |
|-------|---------|--------|
| `appointment.scheduled` | `handlers.on_appointment_scheduled` | Enqueue `appointment_confirmation` unless `send_patient_notification` is explicitly false or the appointment has already started (a visit entered after it happened gets no confirmation). |
| `appointment.cancelled` | `handlers.on_appointment_cancelled` | Enqueue `appointment_cancelled` unless the appointment has already started or its patient was checked in or in the chair. |
| `patient.created` | `handlers.on_patient_created` | Enqueue `welcome`. |
| `patient.updated` | `handlers.on_patient_updated` | Transactional (ADR 0019). When `do_not_contact` is set, cancel the patient's pending WhatsApp drafts (`awaiting_manual` → `skipped`). |
| `budget.sent` | `handlers.on_budget_sent` | Enqueue `budget_sent` (only when `send_method` is `email` or `whatsapp`; staff pick is honoured exactly). |
| `budget.accepted` | `handlers.on_budget_accepted` | Enqueue `budget_accepted`. |
| `budget.reminder_sent` | `handlers.on_budget_reminder_sent` | Enqueue `budget_reminder` with the public quote link (#287 bug 7). Automatic milestones carry `dedup_key` `budget_reminder:<budget_id>:<milestone_days>` (#1115); manual reminders are not deduplicated. |
| `invoice.sent` | `handlers.on_invoice_sent` | Enqueue `invoice_sent` (only when `send_method` is `email` or `whatsapp`). |

### Document delivery

For `budget.sent` and `invoice.sent`, the event and template identify the document type. The outbox holds the UUID in `context_data._pdf_id`. Dispatch removes this field from template variables. The email adapter renders the current PDF in the message locale on every attempt. A stale document or recipient skips delivery. A rendering failure retries without sending a partial message. Legacy rows without a reference retain their original delivery path. Manual WhatsApp prepares a draft for the tray.

## Adding a new event

1. Add the constant to `backend/app/core/events/types.py` (`EventType`).
2. Publish from a service method after `flush()` — the bus runs handlers
   inline, *before* the request commits. Pass `db=db` so transactional
   subscribers can join the transaction (ADR 0019, issue #183).
3. Add the row to the table(s) above.
4. Run `python backend/scripts/generate_catalogs.py` to refresh the
   global catalog.
