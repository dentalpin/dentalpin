---
module: notifications
screen: messages
route: /messages
related_endpoints:
  - GET /api/v1/notifications/logs
  - GET /api/v1/notifications/logs/summary
  - GET /api/v1/notifications/logs/failed-count
  - GET /api/v1/notifications/messages/{message_id}
  - POST /api/v1/notifications/messages/{message_id}/retry
  - POST /api/v1/notifications/messages/{message_id}/cancel
  - GET /api/v1/notifications/patients/{patient_id}/consent-status
related_permissions:
  - notifications.logs.read
  - notifications.logs.manage
  - notifications.preferences.read
related_paths:
  - backend/app/modules/notifications/frontend/pages/messages.vue
  - backend/app/modules/notifications/frontend/components/messages/MessagesLogView.vue
  - backend/app/modules/notifications/frontend/components/messages/PatientMessagesTab.vue
  - backend/app/modules/notifications/frontend/components/messages/PatientConsentStatusCard.vue
  - backend/app/modules/notifications/frontend/components/messages/MessagesRolePermissionsCard.vue
  - backend/app/modules/notifications/frontend/components/timeline/CommunicationMessageDetail.vue
last_verified_commit: 5103972fc
---

# Messages

The **Messages** screen (`/messages`) lists outbound communications across email, WhatsApp, SMS, and web push. The same table and detail slideover are also available in the **Messages** tab on the patient record (including inbound replies).

## Header and navigation badge

- The sidebar entry displays a numeric badge with the count of **failed** outbound messages from the last 7 days.
- The header shows three clickable counters: **Failed (last 30 days)**, **Pending now** (`queued`, `sending`, `awaiting_manual`, plus `failed` messages that still have automatic retries remaining), and **Skipped by consent (30 days)**.
- The 30-day window starts at the clinic's midnight 30 days before today. Clicking **Failed (last 30 days)** or **Skipped by consent (30 days)** filters the list by that status and sets **From date** to the window's first day (and clears **To date**), so the list shows the messages the counter counted. Clicking **Pending now** clears the date range, as that counter has no window. The **Failed** / **Pending** / **Skipped by consent** shortcut buttons only change the status filter.

## Filters and table

- Filter by channel, status (with quick shortcuts **Failed**, **Pending**, and **Skipped by consent**), date range, message type (template), and patient or recipient search.
  Type `rodriguez` to find messages for Rodríguez.
- Active filters are synced to the URL query string so filtered views can be bookmarked or reloaded.
- Each row displays date, channel icon, patient link, recipient address, message type, color-coded status badge (plus concrete skip reason when skipped), attempts, and origin (automatic event or manual).

## Detail slideover and consent status

Selecting any row opens the shared detail slideover used by the patient timeline:

- Shows delivery metadata, provider, timestamps (created, sent, delivered, read), error or skip reason, and rendered content (sandboxed iframe for HTML email, plain text otherwise).
- When the user holds `notifications.preferences.read`, shows the patient's read-only communication status per channel (**Allowed**, **Blocked by patient**, **Unverified consent**, or **No contact details**), WhatsApp/SMS opt-in dates when recorded, opted-out types, and a link to edit preferences on the patient summary tab.

## Retry and cancel

- **Retry** (on `failed` outbound messages): moves the message back to `queued` for immediate dispatch, resets the attempt counter with an audit record, clears any prior `provider_message_id`, `sent_at`, and `delivered_at` values so late webhooks from the previous attempt cannot affect the new send, and re-evaluates current patient consent, opt-outs, channel availability, and appointment freshness (if blocked now, the message becomes `skipped` with the concrete reason). Retrying does **not** re-check the clinic-level `enabled` or `auto_send` toggles for that notification type: it is an explicit staff action on an already-created message. When the row already has a `sent_at` / `provider_message_id` or was closed after an interrupted send (`interrupted while sending; too old to retry`), the screen asks for confirmation before queueing a potentially duplicate send.
- **Cancel** (on `queued`, `awaiting_manual`, or retrying `failed` outbound messages with `attempts < max_attempts`): marks the message as `skipped` (`cancelled_by_user:`) and records the staff member in the audit trail.

## Who can do what

The collapsible **Who can do what** panel (visible to administrators only) renders a read-only matrix of effective messaging permissions per clinic role (`logs.read`, `preferences.read`, `send`, `logs.manage`) from the real RBAC endpoint, with a link to user and role management.

## Permissions

- `notifications.logs.read` grants access to the screen, patient tab, navigation badge, and message details.
- `notifications.logs.manage` allows retrying failed messages and cancelling pending messages (admin only by default).
- `notifications.preferences.read` allows viewing the patient consent status panel.
