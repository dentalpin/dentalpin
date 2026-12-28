---
module: notifications
screen: notifications
route: /settings/notifications
related_endpoints:
  - GET /api/v1/notifications/email-branding
  - POST /api/v1/notifications/email-branding/preview
  - PUT /api/v1/notifications/email-branding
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
screenshots:
  - notifications/email-branding-en.png
related_paths:
  - backend/app/modules/notifications/frontend/components/settings/EmailBranding.vue
  - backend/app/modules/notifications/frontend/pages/settings/notifications.vue
last_verified_commit: dc249aa
---

# Notification settings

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

### Send appointment notices without signed consent

A clinic administrator can enable this switch under **Channels** and save.
It is off by default. It applies to appointment confirmations, reminders
and cancellations, including drafts prepared for manual WhatsApp delivery.
The patient's contact and notification opt-outs still apply. The system
templates omit treatment and notes. Other message types keep their usual
consent rules.

### Add appointments to calendars

Under **Channels**, turn on **Add appointments to calendars from email** and save. This setting defaults to off for each clinic.

Patients can open the `appointment.ics` file attached to confirmations and reminders in Apple Calendar or Outlook. The bundled templates also offer a Google Calendar button. Clicking it shares the appointment title, clinic location and times with Google. The file and link omit people's names and clinical details.

For a custom HTML email, wrap the whole link and attachment hint in a condition.

```html
{% if calendar_google_url %}
<a href="{{ calendar_google_url }}">Add to my calendar</a>
<p>For Apple Calendar and Outlook, open the attached .ics file.</p>
{% endif %}
```

Send another confirmation after moving an appointment. Cancellation emails include a cancellation file. Patients may need to edit or delete imported copies and Google events manually.

### Include the online link when sending quotes

Under **Channels**, **Include the online link when sending quotes** is enabled by default. When on, quote emails keep the button to review and sign the quote online alongside the PDF attachment, quote reminders include the link, and WhatsApp templates receive `public_url`.

Turn this off and save if the clinic address is not reachable from outside (for example, on a private network). While off, `public_url` is blanked in quote emails, quote reminders, WhatsApp messages, manual drafts and retries so no broken link reaches patients regardless of whether the clinic uses system or custom templates.

### Email design

Open **Settings → Notifications** and look for **Email design** above
the mail server settings. This option is available to administrators.

1. Select **Upload logo** and choose a PNG (.png) or JPEG (.jpg or .jpeg) up to
   512 KiB and 1024 × 1024 pixels. Saving automatically reduces the logo
   if needed to keep the email small. Leave it blank to show the clinic name.
2. Use the **Accent colour** picker or enter a code such as `#00695C`.
   The header, buttons and informational callouts use that colour with
   black or white text for contrast.
3. Review the fictional example. Check that the logo stands out against
   the background, then select **Save** in this card.

If you have access to online booking settings and a design is available,
select **Copy from online booking**. This makes a one-time copy. To pick
up later changes, copy and save again.

Previewing sends no mail. The logo travels inside the email. Recipients
who block images can see the clinic name as alternative text. To return
to the blue design, select **Restore defaults** and **Save**.

![Email preview in dark mode with a light accent and dark text](../../../../screenshots/notifications/email-branding-en.png)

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

The descriptions explain when each message applies. Check **Channels** for the preferred delivery method and fallback. The actual channel can vary by recipient.

The per-type table controls which events notify at all
(enabled / auto-send / hours-before). It includes invoice sent, quote
reminders (7/14 days) and recall reminders. The reminder's hours-before
must be a whole number from 1 to 168 (one week); with any other value the
field shows an error and the settings can't be saved.


## Reminder timing

For **Appointment reminder**, **Hours before** remains the default.
The reminder reads as one sentence: **Send [number] [hour(s) before / open day(s) before] at [time]**. To count openings, choose **open days before**, enter 1 to 30 and a clinic-local time from the list (24 h, every 30 minutes), then save. In this mode a **Fallback: N h** link below the sentence opens the lead time in hours that is used if the calendar becomes unavailable. It opens by itself when the stored value is invalid, so it can be corrected.
With one day's notice and a closed weekend, Monday reminders are prepared on Friday. Closures and special openings count.

If an appointment is booked after the cutoff, the scheduler prepares its reminder on the next sweep, **even at night**, provided the appointment is still scheduled or confirmed and has not started. For example, a Monday visit booked on Saturday night is processed that night. Manual WhatsApp creates a draft for staff to send.

If Schedules is inactive or the clinic has no weekly shifts, the selector hides open days. Existing open-day reminders use the hours lead time and the system logs a warning. Restoring the calendar resumes the saved mode unless you saved the change to hours.

## Recall reminder

In **Communications → Notifications**, find **Recall reminder**.
Under **Options**, the default is **Send when created**. To remind
patients closer to the review, select **14 days before** or another
lead of 1 to 60 calendar days. Turn on **Enabled** and **Auto-send**
and save.

The lead counts back from the review date or the first day of the
month if there is no exact date. For a June recall with no exact date,
14 days' notice means May 18. The job runs at 09:00 clinic time. If
you add a recall after its planned reminder day, the next run prepares
the reminder while the recall is still current.

The job skips overdue recalls. It can catch up for seven days after
the planned reminder day, or after creation if the recall was added later.
Any recent edit, including postponement, reopens that seven-day window.
It only covers pending or unanswered recalls without a linked visit.
Moving a recall to another month can trigger another reminder.
To let patients book online, paste the booking link in the
[template](notification_templates.md). With manual WhatsApp, staff
send the draft from the tray. For approved WhatsApp templates, use one
that does not require the reason for scheduled reminders.

If you switch back to **Send when created**, recalls added while scheduled
mode was active do not receive a creation notice retroactively.
