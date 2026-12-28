---
module: notifications
last_verified_commit: dc249aa
---

# Notifications — technical overview

Central multi-channel notification gateway: templates, per-patient
channel preferences, clinic settings, delivery logs, and a single
`POST /send` entry point that resolves the channel per recipient.

Manual WhatsApp restore validates and saves the system text or a plain-text default built from the localized bundled title. Appointments include date and time. Quote links are optional. Only explicit restoration writes this fallback. A missing or invalid default leaves the saved row untouched.

## Channels

- **email** — via clinic SMTP settings (`/smtp-settings`, testable).
- **whatsapp** — opt-out prefs (`whatsapp_opt_in_at` consent trail).
- **sms** (roadmap #231 PR1) — `Channel.SMS`; resolves to
  `patients.phone` (E.164, single source of truth — no separate
  `sms_phone` column in v1). Text-only: no attachments. Opt-out like
  email/whatsapp: explicit `sms_enabled=False` blocks (even
  `force_send`); a missing prefs row means reachable.
  `sms_opt_in_at` mirrors the whatsapp consent trail.
  Per-clinic cost guard: `sms_daily_limit` (default 100/UTC day,
  `0` = blocked, skips and inbound rows don't consume). An exhausted
  cap behaves like an unreachable channel: with `fallback_enabled`
  the next connected channel takes the send, and only when none is
  viable is the row skipped with `sms_rate_limited`. Email/whatsapp
  are uncapped flat-rate transports. Delivery itself arrives with the `sms_gateway`
  module (pluggable providers); until then SMS resolves but has no
  transport backend.
The dispatch boundary normalizes structured clinic addresses on a copy of the message context. Manual text rendering and editor examples reuse the email formatter, including for previously queued messages.

- **push** (issue #63) — browser WebPush via `pywebpush` (async send,
  10 s timeout, 24 h TTL, 4 KB payload cap). One VAPID pair per
  deployment (`DENTALPIN_VAPID_PRIVATE_KEY`, env only). Patient flow:
  a single-use token is minted via API
  (`POST /push/subscribe-tokens`, 24 h expiry); the patient opens
  `/p/push/<token>` and the browser redeems it with its subscription
  (`GET`/`POST /public/push/subscribe/<token>`, no auth — the token
  is the auth). 410/404 endpoints prune on send; logs show
  `push:<n>` recipients. System push templates (title + body, es/en)
  are seeded by `notif_0008`; clinic rows per key/locale override them. A regional locale with no row of its own uses its base language's row (`pt-BR` -> `pt`; clinic rows first, then system rows; not for WhatsApp provider templates). Push and SMS rows exist in es/en only: any other language uses the English system row. Service worker:
  `backend/app/modules/notifications/frontend/public/push-sw.js`
  (served at `/push-sw.js`; uninstalling the module drops it).

The insert button consumes the optional flag from the same per-type and per-channel field list used for validation. A defined, non-null check keeps numeric zero intact in minimal and full contexts.

## API surface

- `DELETE /api/v1/notifications/templates/{template_id}`
- `GET /api/v1/notifications/logs`
- `GET /api/v1/notifications/preferences/patient/{patient_id}`
- `GET /api/v1/notifications/settings`
- `GET /api/v1/notifications/smtp-settings`
- `GET /api/v1/notifications/templates`
- `GET /api/v1/notifications/templates/{template_id}`
- `POST /api/v1/notifications/send`
- `POST /api/v1/notifications/smtp-settings/test`
- `POST /api/v1/notifications/templates`
- `POST /api/v1/notifications/test`
- `POST /api/v1/notifications/push/subscriptions`
- `POST /api/v1/notifications/push/subscribe-tokens`
- `GET /api/v1/notifications/public/push/subscribe/{token}`
- `POST /api/v1/notifications/public/push/subscribe/{token}`
- `PUT /api/v1/notifications/preferences/patient/{patient_id}`
- `PUT /api/v1/notifications/settings`
- `PUT /api/v1/notifications/smtp-settings`
- `PUT /api/v1/notifications/templates/{template_id}`

The message log’s `patient_search` folds the full patient name. The destination uses escaped `ILIKE`.

## Appointment notices without signed consent

`notif_0010` adds `clinic_notification_settings.care_without_consent` with a
database default of `false`. Its downgrade removes the column. The existing
settings API reads the flag and requires `notifications.settings.write` to change it.

The setting waives the signed purpose and verified contact binding for appointment
confirmation, reminder, and cancellation notices. Manual WhatsApp also waives
the affirmative WhatsApp opt-in for those notices. Recipient checks still
enforce do-not-contact, per-notice opt-outs, channel opt-outs, active patient
status, a current contact address and a matching queued recipient. The Home
reminder preview uses the same setting as queue preparation. System email
templates omit treatment and notes.

## Email design

Core migration `0013` creates `clinic_branding`, keyed by clinic. Downgrade
drops only that table and discards the saved design. There is no backfill.
The email renderer reads the row for the supplied clinic at delivery time.
Messages already queued therefore use the design current when sent.

- `GET /api/v1/notifications/email-branding` returns the current design and an
  optional booking snapshot via the active registry (ADR 0020). No booking
  module, capability, permission or saved design means no copy button.
- `POST /api/v1/notifications/email-branding/preview?locale=en` renders a
  bundled reminder with synthetic values. It never writes or sends.
- `PUT /api/v1/notifications/email-branding` replaces the design. Both
  operations take a nullable `accent_color` (`#RRGGBB`) and a nullable
  `logo` containing `filename` and base64 `data`. Empty values restore
  the default. See [permissions](permissions.md).

Static PNG and JPEG files must match the extension, fit within 512 KiB
and measure at most 1024 pixels on either axis. Core strips metadata,
fits the image within 600 × 200 pixels without enlargement or cropping,
then optimises the PNG. If it exceeds 64 KiB, the encoder retries smaller
sizes from the original, preserving transparency. The limit applies before
MIME transfer encoding. Direct uploads accept only `.png`, `.jpg` and
`.jpeg`. Booking supplies an already sanitised PNG, including when the
original booking image was WebP. The editor previews the PNG in
a sandboxed frame with a restrictive content security policy.

After Jinja rendering, the shared layout receives inline header, button,
informational callout and link styles. The header, buttons and informational
callouts use the same black or white text for maximum contrast. Warning,
error and success messages retain their original colours.
Light link colours darken until contrast reaches 4.5 against the grey
background. SMTP nests HTML and its CID image in `multipart/related`
inside `multipart/alternative`. Plain text, subjects, provider selection
and standalone documents are unchanged. See [ADR 0043](../../adr/0043-clinic-email-branding.md).

## Frontend

- `backend/app/modules/notifications/frontend/pages/settings/notifications.vue` → `/settings/notifications`

## Permissions

`templates.read`, `templates.write`, `preferences.read`, `preferences.write`, `logs.read`, `send`, `settings.read`, `settings.write`, `push.read`, `push.write`

See [`./permissions.md`](./permissions.md) for the full role mapping.

Type descriptions name the event only. Automatic channel selection and fallback still operate at clinic level and are resolved for each recipient.

## Events

- **Emits:** _(none)_
- **Subscribes:** `appointment.cancelled`, `appointment.scheduled`, `budget.accepted`, `budget.sent`, `invoice.sent`, `patient.created`

See [`./events.md`](./events.md) for the per-event detail (when the
module participates in the event bus).

## See also

- Module CLAUDE notes: `backend/app/modules/notifications/CLAUDE.md`
- [Documentation portal contract](../../technical/documentation-portal.md)

## Recall timing (#1958)

The settings PUT merges `settings.recall_reminder` with the existing
entry. `recall_mode` accepts `created` (default) or `before_due`.
`days_before` is a strict integer from 1 to 60, default 14. See the
[recall reminder rules](../recall_reminders/overview.md).

## Clinic calendar provider

Read the optional calendar through the active module registry as described in [What is live at runtime](../creating-modules.md#what-is-live-at-runtime) and ADR 0020. The notifications module never queries schedules tables or imports the optional module.

The settings API reports `open_days_status` as `available`, `schedules_unavailable` or `no_weekly_hours`. A PUT requesting `reminder_mode=open_days` without a usable calendar returns 422. If the calendar becomes unavailable later, the sweep logs a warning and uses the saved `hours_before` without overwriting the selected mode.

The local cutoff starts eligibility. A future scheduled appointment booked after that cutoff is picked up on the next sweep, even at night. The existing per-appointment and start-time deduplication key still applies.
## Appointment calendars (#1724)

`settings.appointment_calendar.enabled` in the clinic notification JSON defaults to off. The email adapter reads the clinic and patient-scoped visit at delivery, including retries. Keep calendar bytes and links out of the outbox and other channels. The editor uses synthetic examples independently of delivery settings. An imported file or Google Calendar copy may require manual changes.

With the switch enabled, confirmation and reminder templates receive `calendar_google_url` and SMTP sends a `text/calendar` PUBLISH attachment alongside the alternative body. Cancellation uses CANCEL and the same UID without a link. The filename is `appointment.ics` in every language. If calendar preparation fails, the email adapter logs the exception and sends the message without the attachment or link. No new public endpoint, subscription or automatic email on edit. The link opens a separate copy on Google Calendar.

## Quote online link setting (#1716)

`settings.budget_public_link.enabled` in the clinic notification JSON defaults to on (`true`, no migration). When enabled, `budget_sent` and `budget_reminder` keep the real `public_url` so patients can review and sign quotes online alongside the PDF attachment in email and WhatsApp.

When explicitly set to `false`, a single policy helper (`apply_budget_public_link_policy` / `budget_public_link_enabled` in `service.py`) blanks `public_url` at enqueue, at dispatch (covering every channel, manual WhatsApp drafts and outbox retries) and when rerendering message detail, so neither system nor custom templates render a link.
