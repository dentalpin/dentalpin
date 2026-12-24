---
module: notifications
screen: notification_templates
route: /settings/communications/templates
related_endpoints:
  - GET /api/v1/notifications/templates/editor/{template_key}
  - POST /api/v1/notifications/templates/editor/{template_key}/preview
  - PUT /api/v1/notifications/templates/editor/{template_key}
  - DELETE /api/v1/notifications/templates/editor/{template_key}
related_permissions:
  - notifications.templates.read
  - notifications.templates.write
related_paths:
  - backend/app/modules/notifications/frontend/components/settings/NotificationTemplatesPage.vue
last_verified_commit: c2ec538
---

# Notification templates

Open **Settings → Notifications → Templates**. Select a message type,
channel, and template language. The status shows whether that combination
uses clinic text or a system default, or has no system text.

- **Email** supports a subject, an HTML body, and optional plain text. When Online Booking is enabled, the message type list also includes **Online request: confirm by email**, **Online request: declined**, and **Confirmed online request (staff)** (email only).
- **WhatsApp** supports plain text when the clinic has selected manual WhatsApp.
  Use the provider settings for approved WhatsApp templates.
- **SMS and Web Push** show the configured copy in read-only mode. Their standard text exists in Spanish and English; in any other language patients get the English text.

The clinic address appears on one line. Missing address parts are skipped.

An uncustomized email opens with the system subject and HTML content ready to edit; it is not saved until you make a change and choose **Save**. Manual WhatsApp similarly shows system text when available. Your email content is placed inside the clinic email layout, including its header, footer and styles. Previously saved complete HTML documents keep their existing layout.

The **+** button adds the condition for an optional variable automatically. If the value is missing, that part of the message stays blank.

Choose a variable to insert it in the last focused field. Some fields are
optional. You can omit optional sample values in the preview to check that
your template still reads correctly. The preview uses fictional examples.
Scroll inside the email preview to see the whole message, or choose
**Expand** to open it full screen.
Save after checking the result. The server reports syntax and variable
errors next to the affected field.

To remove an email override, choose **Restore default** and confirm. Any
provider mapping is preserved.

For manual WhatsApp, choose **Restore default** and confirm to save the standard text for the selected message and language. This also works when the current text is empty or invalid. A failed save keeps the last saved text. Provider mappings and prepared drafts stay intact.

Email previews include the logo and colour saved in [Notification settings](settings_notifications.md). Restoring template text keeps the design.

## Permissions

- `notifications.templates.read` allows viewing and previewing.
- `notifications.templates.write` allows saving and restoring.
