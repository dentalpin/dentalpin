---
module: notifications
last_verified_commit: 0f9f943
---

# Notifications — permissions

> _Scaffolded stub — replace with proper documentation when this module is next touched._

Returned by `NotificationsModule.get_permissions()`
(relative names; the registry namespaces them as `notifications.<name>`).

| Permission | Allows | Required by |
|------------|--------|-------------|
| `notifications.templates.read` | View templates and preview with synthetic data. | `GET /api/v1/notifications/templates`, `GET /api/v1/notifications/templates/{template_id}`, `GET /api/v1/notifications/templates/editor/{template_key}`, `POST /api/v1/notifications/templates/editor/{template_key}/preview` |
| `notifications.templates.write` | Change clinic copy. The editor supports email and selected manual WhatsApp. | `POST /api/v1/notifications/templates`, `PUT/DELETE /api/v1/notifications/templates/{template_id}`, `PUT/DELETE /api/v1/notifications/templates/editor/{template_key}` |
| `notifications.preferences.read` | Read a patient's notification preferences and read-only per-channel consent status. | `GET /api/v1/notifications/preferences/patient/{patient_id}`, `GET /api/v1/notifications/patients/{patient_id}/consent-status` |
| `notifications.preferences.write` | Update a patient's notification preferences and WhatsApp opt-in consent. | `PUT /api/v1/notifications/preferences/patient/{patient_id}` |
| `notifications.logs.read` | Read message logs, summary counters, failed-count badge, a patient's conversation thread, the details of one message, and which channels are configured for the clinic. | `GET /api/v1/notifications/logs`, `GET /api/v1/notifications/logs/summary`, `GET /api/v1/notifications/logs/failed-count`, `GET /api/v1/notifications/conversations/{patient_id}`, `GET /api/v1/notifications/channels` (#207), `GET /api/v1/notifications/messages/{message_id}` (#1611: delivery state, error and content; template sends are re-rendered and flagged `rerendered`; other clinics' ids are 404). |
| `notifications.logs.manage` | Retry failed outbound messages (re-checking consent and gateway rules, with auditable attempt reset) and cancel queued, manually pending, or retrying failed (`attempts < max_attempts`) outbound messages. Admin only by default. | `POST /api/v1/notifications/messages/{message_id}/retry`, `POST /api/v1/notifications/messages/{message_id}/cancel` |
| `notifications.send` | Send a notification. Home also requires `agenda.appointments.read` for the preview and batch. Only future scheduled visits in the current clinic qualify. | `POST /api/v1/notifications/send`, `POST /api/v1/notifications/appointment-reminders/preview`, `POST /api/v1/notifications/appointment-reminders` |
| `notifications.push.read` | View a patient's push subscriptions + the deployment VAPID public key. | `GET /api/v1/notifications/push/subscriptions`, `GET /api/v1/notifications/push/vapid-public-key` |
| `notifications.push.write` | Register/remove a patient's browser push subscription; mint patient subscribe tokens. | `POST /api/v1/notifications/push/subscriptions`, `DELETE /api/v1/notifications/push/subscriptions/{id}`, `POST /api/v1/notifications/push/subscribe-tokens` |
| `notifications.settings.read` | Read clinic notification settings, incl. `preferred_channel` / `manual_channels` / computed `available_channels` — every manual-send surface needs it to render its channel buttons (#287), so all staff roles except hygienist hold it. | `GET /api/v1/notifications/settings` |
| `notifications.settings.write` | Change clinic notification settings (per-type toggles + channel configuration). Admin only. | `PUT /api/v1/notifications/settings`, `GET /api/v1/notifications/email-branding`, `PUT /api/v1/notifications/email-branding`, `POST /api/v1/notifications/email-branding/preview`. The booking snapshot also requires `online_booking.settings`. |

## Role assignment

See `backend/app/core/auth/permissions.py` for the canonical role table.

## Adding a new permission

1. Add the relative name to `get_permissions()` in
   `backend/app/modules/notifications/__init__.py` (or `module.py`).
2. Add the namespaced form to the relevant role(s) in
   `backend/app/core/auth/permissions.py`.
3. Add a row to the table above.
4. Annotate the endpoint(s) with `Depends(require_permission(...))`.
5. Update `frontend/app/config/permissions.ts` if it gates UI.

The editor selection returns the bundled email subject and content blocks when no clinic override exists, without persisting them. Manual WhatsApp returns the system text when available. Email content fragments use the shared base layout in preview and delivery; legacy whole HTML documents and templates extending a base keep their original layout. The default email subject follows the localized file title (#1204).
