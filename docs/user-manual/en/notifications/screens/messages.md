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
related_permissions:
  - notifications.logs.read
  - notifications.logs.manage
related_paths:
  - backend/app/modules/notifications/frontend/pages/messages.vue
  - backend/app/modules/notifications/frontend/components/messages/MessagesLogView.vue
  - backend/app/modules/notifications/frontend/components/timeline/CommunicationMessageDetail.vue
last_verified_commit: f0bf8b93
---

# Messages

The **Messages** screen (`/messages`) lists outbound communications across email, WhatsApp, SMS, and web push.

## Header and navigation badge

- The sidebar entry displays a numeric badge with the count of **failed** outbound messages from the last 7 days.
- The header shows three clickable counters: **Failed (last 30 days)**, **Pending now** (`queued`, `sending`, `awaiting_manual`, plus `failed` messages that still have automatic retries remaining), and **Skipped by consent (30 days)**.

## Filters and table

- Filter by channel, status (with quick shortcuts **Failed**, **Pending**, and **Skipped by consent**), date range, message type (template), and patient or recipient search.
- Active filters are synced to the URL query string so filtered views can be bookmarked or reloaded.
- Each row displays date, channel icon, patient link, recipient address, message type, color-coded status badge (plus concrete skip reason when skipped), attempts, and origin (automatic event or manual).

## Detail slideover

Selecting any row opens the shared detail slideover used by the patient timeline:

- Shows delivery metadata, provider, timestamps (created, sent, delivered, read), error or skip reason, and rendered content (sandboxed iframe for HTML email, plain text otherwise).

## Retry and cancel

- **Retry** (on `failed` outbound messages): moves the message back to `queued` for immediate dispatch, resets the attempt counter with an audit record, clears any prior `provider_message_id`, `sent_at`, and `delivered_at` values so late webhooks from the previous attempt cannot affect the new send, and re-evaluates current patient consent, opt-outs, channel availability, and appointment freshness (if blocked now, the message becomes `skipped` with the concrete reason). Retrying does **not** re-check the clinic-level `enabled` or `auto_send` toggles for that notification type: it is an explicit staff action on an already-created message. When the row already has a `sent_at` / `provider_message_id` or was closed after an interrupted send (`interrupted while sending; too old to retry`), the screen asks for confirmation before queueing a potentially duplicate send.
- **Cancel** (on `queued`, `awaiting_manual`, or retrying `failed` outbound messages with `attempts < max_attempts`): marks the message as `skipped` (`cancelled_by_user:`) and records the staff member in the audit trail.

## Permissions

- `notifications.logs.read` grants access to the screen, navigation badge, and message details.
- `notifications.logs.manage` allows retrying failed messages and cancelling pending messages (admin only by default).
