---
module: notifications
screen: notifications
route: /settings/notifications
related_endpoints:
  - DELETE /api/v1/notifications/templates/{template_id}
  - GET /api/v1/notifications/logs
  - GET /api/v1/notifications/preferences/patient/{patient_id}
  - GET /api/v1/notifications/settings
  - GET /api/v1/notifications/smtp-settings
  - GET /api/v1/notifications/templates
  - GET /api/v1/notifications/templates/{template_id}
  - POST /api/v1/notifications/send
  - POST /api/v1/notifications/smtp-settings/test
  - POST /api/v1/notifications/templates
  - POST /api/v1/notifications/test
  - PUT /api/v1/notifications/preferences/patient/{patient_id}
  - PUT /api/v1/notifications/settings
  - PUT /api/v1/notifications/smtp-settings
  - PUT /api/v1/notifications/templates/{template_id}
related_permissions:
  - notifications.templates.read
  - notifications.templates.write
  - notifications.preferences.read
  - notifications.preferences.write
  - notifications.logs.read
  - notifications.send
  - notifications.settings.read
  - notifications.settings.write
related_paths:
  - backend/app/modules/notifications/frontend/pages/settings/notifications.vue
last_verified_commit: 0f9f943
---

# /settings/notifications

> _Scaffolded stub — replace with proper documentation when this module is next touched._

_Screen `/settings/notifications` of the `notifications` module._

## Permissions

- `notifications.templates.read`
- `notifications.templates.write`
- `notifications.preferences.read`
- `notifications.preferences.write`
- `notifications.logs.read`
- `notifications.send`
- `notifications.settings.read`
- `notifications.settings.write`

## What this screen does

Clinic-wide notification configuration.

Open [Templates](notification_templates.md) to edit email or manual
WhatsApp text by message type and language.

### Channels (#287)

The **Channels** card at the top decides which wire the clinic talks to
patients on:

- **Preferred channel** — Email, WhatsApp or SMS; every automatic message
  (booking confirmation, reminder, welcome, quote accepted, …) goes out
  on this channel first. WhatsApp is selectable only once the Kapso
  integration is connected for the clinic; SMS only once an SMS provider
  is configured (Settings → Integrations → SMS gateway).
- **Fallback** — when the preferred channel cannot deliver (no phone,
  no approved WhatsApp template), try the other configured channel
  instead of silently skipping.
- **Send buttons** — which manual Send buttons the rest of the app
  shows (appointment, quote, invoice). At least one is required.
- **SMS daily limit** — max outbound SMS per day for the clinic
  (default 100); exhausted sends wait for the next channel or day.

If WhatsApp or SMS was disconnected after it was chosen, the page opens
with it unticked under Send buttons and, if it was the preferred channel,
with Email as preferred channel. **Save** then shows, so you can store
the change; saving keeps working.

### Message types

The per-type table controls which events notify at all
(enabled / auto-send / hours-before). It includes invoice sent, quote
reminders (7/14 days) and recall reminders. The reminder's hours-before
must be a whole number from 1 to 168 (one week); with any other value the
field shows an error and the settings can't be saved.


## Reminder timing

For **Appointment reminder**, **Hours before** remains the default.
To count openings, select **Open days before**, enter 1 to 30 days and a clinic-local time, then save.
With one day's notice and a closed weekend, Monday reminders are prepared on Friday. Closures and special openings count.

If an appointment is booked after the cutoff, the scheduler prepares its reminder on the next sweep, **even at night**, provided the appointment is still scheduled and has not started. For example, a Monday visit booked on Saturday night is processed that night. Manual WhatsApp creates a draft for staff to send.

If Schedules is inactive or the clinic has no weekly shifts, the selector hides open days. Existing open-day reminders use the hours lead time and the system logs a warning. Restoring the calendar resumes the saved mode unless you saved the change to hours.
