# Notifications module

The message log folds the full patient name with `fold_contains` and matches the destination literally with escaped `ILIKE`.

Multi-channel notification **gateway**: our own communications logic
(channel resolution, consent, templates, outbox, logging) with pluggable
adapters that put a rendered message on the wire. Email ships built-in;
WhatsApp arrives via the `whatsapp_kapso` community module (Phase 2).
Heavy subscriber + now a publisher. See ADR 0016.

## Document delivery (#1714)

The `budget.sent` and `invoice.sent` handlers enqueue `_pdf_id` as a UUID string. Only the matching event and template pair can promote it to adapter metadata. Keep it out of provider template variables. The email adapter resolves the document by clinic and checks patient, address and status at each attempt. Missing or stale documents are skipped. Rendering failures retry through the outbox without storing the PDF or sending an incomplete email. Bundled quote emails and WhatsApp defaults keep `public_url` by default alongside the PDF; `settings.budget_public_link.enabled` (default `true`, no migration) blanks `public_url` in one place (`apply_budget_public_link_policy`) across quote sends, reminders, WhatsApp drafts, retries and message-detail rerenders when turned off.
## Appointment calendars (#1724)

`settings.appointment_calendar.enabled` in the clinic notification JSON defaults to off. The email adapter reads the clinic and patient-scoped visit at delivery, including retries. Keep calendar bytes and links out of the outbox and other channels. If calendar preparation fails, the email adapter logs the exception and sends the email without the attachment or link. The editor uses synthetic examples independently of delivery settings. An imported file or Google Calendar copy may require manual changes.

## Home reminders (#1587)

The appointment-reminders preview returns contact flags only. The send endpoint locks future scheduled visits and shares tasks.enqueue_reminder and the appointment/start key with the sweep. Explicit WhatsApp requires a manual adapter. Automatic delivery uses the clinic order and fallback, excluding disabled mail. Background dispatch after commit is limited to newly prepared rows. Normal outbox retries still apply.

## Architecture

- `channels/` — the **public contract** vendor modules import:
  `ChannelAdapter` protocol, `OutboundMessage`/`AdapterResult`, `Channel`
  enum, and the idempotent `channel_registry` (pre-loads `EmailAdapter`).
- `channels/push_adapter.py` + `channels/vapid.py` — built-in WebPush
  channel (T6): VAPID-gated `supports`, fan-out to the patient's
  subscriptions, 410/404 prune. Registered from `on_activate` like email.
- `branding_router.py` — `notifications.settings.write` gates clinic design, preview and restore. Read the active booking capability only with `online_booking.settings`. Never query its tables or include images in outbox context. The core mailer and template editor share `apply_branding` (ADR 0043). Only informational callouts follow the accent. Keep email uploads to PNG/JPEG and use `compact_logo` on save and booking import (600 × 200 px, 64 KiB maximum before MIME encoding).
- `push.py` — `PushSubscriptionService`: subscription registry (upsert by
  endpoint).
  A vendor module `depends=["notifications"]` and calls
  `channel_registry.register(...)` from its `on_activate()` (ADR 0020 — never at import time, #325). The built-in EmailAdapter registers the same way from `NotificationsModule.on_activate`; the loader activates `notifications` before its vendors, so email is still always present first.
- `gateway.py` — `NotificationGateway.enqueue` (consent gate → channel
  resolution → persist `queued` row → publish) and `dispatch_outbox`
  (the scheduled sender, retry + backoff). **No network in a request.**
  Before each send, an `appointment_confirmation` / `appointment_reminder`
  row whose `context_data.appointment_id` points to a `cancelled` or
  `no_show` appointment is `skipped` with `appointment_inactive`, never
  tried or retried, so it cannot follow the cancellation notice (#1529).
  Likewise one whose appointment has started (`start_time` passed, or
  `checked_in` / `in_treatment` / `completed`) is `skipped` with
  `appointment_started`; `on_appointment_scheduled` queues no confirmation
  for an appointment booked after its start (#1656).
  `appointment_cancelled` itself is not rechecked; `on_appointment_cancelled`
  queues none for an appointment that has already started or whose patient
  was checked in or in the chair (#1311).
  `check_dispatch_eligibility` runs before each send and on manual retry:
  in addition to verified consent and WhatsApp opt-in, it now also skips
  rows when the patient is marked `do_not_contact`, has opted out of that
  notification type (`patient_opted_out_of_<type>`), or has disabled that
  channel (`patient_opted_out_<channel>`, except window-bound WhatsApp
  session replies). `_dispatch_one` strips internal `METADATA_ONLY_KEYS`
  (`skip_detail`, `channel_reasons`, `_manual_actions`) from the context
  copy passed to adapters without removing them from `msg.context_data`.
  `reap_stuck_sending` (job `notifications_stuck_reaper`, every 5 min)
  rescues rows left in `sending` by a restart or crash mid-send: after
  `STALE_SENDING_AFTER` (30 min since the row's `updated_at`) the row goes
  back to `failed`, due at once. The interrupted attempt stays counted, so
  a row that has used `max_attempts` stays `failed` without a retry (#1280).
  Trade-off: this is at-least-once. If the provider accepted the message
  but the process died before the `sent` commit, the retry sends it a
  second time. The 30 min horizon is far above every adapter timeout
  (SMTP 30 s per step, Kapso 30 s, push and webhook-WhatsApp 10 s), so a send
  still in flight is never reaped; only a dead worker leaves a row that
  long. A missing reminder is worse than a rare duplicate.
  Age cap: a row stuck longer than `RETRY_STUCK_SENDING_WITHIN` (24 h,
  e.g. from before the reaper existed) is not retried. It ends `failed`
  with "interrupted while sending; too old to retry", no `next_attempt_at`
  and `max_attempts` lowered to its `attempts`, so the outbox never picks
  it up. A reminder stuck since before its appointment never goes out after it.
  SMS resolves like WhatsApp minus the Meta template gate (text-only,
  either message kind), gated by per-patient `sms_enabled` and a
  per-clinic `sms_daily_limit` (default 100/day, skips log
  `sms_rate_limited`).
- Verified intake choices are applied through `set_verified_consents` during administrative review; issuing an intake must not enroll a patient.
- Organizational appointment care notices (`CARE_NOTIFICATION_TYPES`: `appointment_confirmation`, `appointment_reminder`, `appointment_cancelled`) can bypass signed verified-consent and WhatsApp opt-in gates when the clinic enables `care_without_consent` (off by default); explicit patient opt-outs (`do_not_contact`, per-type, per-channel), inactive patients, missing contacts and recipient address matching always remain enforced, and commercial types are unaffected.
- The dispatch boundary normalizes structured clinic addresses on a copy of the message context. Manual text rendering and editor examples reuse the email formatter, including for previously queued messages.
- `service.py` — CRUD for templates/preferences/settings/SMTP + the
  `should_send_notification` consent check. No send path here anymore.
  `get_template` resolves clinic row before system row; inside each tier a
  regional locale falls back to its base (`pt-BR` -> `pt`), like the file
  loader in `core/email`. WhatsApp (provider templates are approved per
  language) and `exact_locale=True` (the create duplicate check) match exactly.
  Push and SMS system rows ship in es/en only, so a push/SMS lookup that finds
  nothing for the locale (or its base) ends with the English system row, as
  email ends with the English file template (#1766).
- Tables: `communication_messages` (outbox + audit), `notification_templates`,
  `notification_preferences`, `clinic_notification_settings`,
  `clinic_channel_settings`, `clinic_smtp_settings`.

## Optional adapter hooks

- `normalize_recipient(db, clinic_id, address)` can normalize a recipient or
  return `None` to let the gateway fall back to another channel.
- `requires_whatsapp_opt_in = True` requires recorded consent. Only a clinic
  using such an adapter sees the consent control on the patient screen.
  `supports_session_replies = False` disables session replies for the adapter.
- `requires_provider_template = False` allows proactive WhatsApp without a
  provider template. Approved provider templates never receive the internal
  `appointment_id` and `appointment_start_at` context keys.
- When `OutboundMessage.metadata["literal_body"]` is true, preserve
  `body_text` as caller-supplied copy. Otherwise an adapter can render
  template text with the supplied variables.
- `SendStatus.DEFERRED` and an optional `AdapterResult.body_text` leave the
  rendered draft awaiting manual delivery. `manual_delivery = True` labels
  a sent row as staff-declared when its recorded provider has that capability.
  Consent withdrawal, a disabled
  WhatsApp preference, a transactional `patient.updated` event setting
  `do_not_contact`, or erasure cancels an outstanding draft.

The email editor supports `booking_received` for online booking. This transactional receipt has no confirmation token. Guard the entire call sentence with `{% if clinic_phone %}` in both bodies. Keep it separate from notification preferences and manual sends.

## Public API

Type descriptions name the event only. Automatic channel selection and fallback still operate at clinic level and are resolved for each recipient.

Routes mounted at `/api/v1/notifications/` (templates, preferences,
settings, logs).

`GET /messages/{message_id}` (`notifications.logs.read`, #1611) is the detail
the patient timeline opens (`message_detail.py`). It filters by `ctx.clinic_id`
(another clinic's id is a 404). `body_text` is returned literally
(`rerendered: false`); a template send stores no copy, so it is rendered again
from `context_data` with the dispatch renderer (`EmailService.render_templated`
plus the clinic branding for email, `render_whatsapp_text` for other channels)
and flagged `rerendered: true`. Without a template or context, `content` is
null and `content_unavailable_reason` is `template_not_found`,
`context_unavailable` (erased) or `render_failed`. Keep it in step with
`_dispatch_one`: a change to how dispatch picks the template must change both.
The frontend side is the `patient.timeline.entryDetail` slot entry
(`components/timeline/CommunicationMessageDetail.vue`); HTML only ever renders
in a sandboxed iframe through `utils/emailPreview.ts`.

The insert button consumes the optional flag from the same per-type and per-channel field list used for validation. A defined, non-null check keeps numeric zero intact in minimal and full contexts.

The template editor lives at `/settings/communications/templates`. Bundled email title and content blocks prefill unsaved selections; manual WhatsApp uses the system row when present. Email fragments render inside `base.html` in both preview and delivery; pre-existing complete HTML documents or templates extending a base keep their own layout. An empty subject uses the localized bundled title from #1204.
 The
`/templates/editor/{template_key}` API selects a clinic, message type, channel,
and locale. Read holders can preview with a synthetic context. Write holders
can save or restore email and manual WhatsApp copy. SMS and Push are
read-only. The editor validates the supported Jinja subset and optional
variables. Keep `template_variables.py` aligned with the event producers.
Manual WhatsApp restore validates and saves the system text or a plain-text default built from the localized bundled title. Appointments include date and time. Quote links are optional. Only explicit restoration writes this fallback. A missing or invalid default leaves the saved row untouched.

The email editor includes `booking_confirmation`, `booking_rejection`, and `booking_staff_alert` when online booking is active (#1589, #1728). All three are email-only (`EMAIL_ONLY_KEYS`, 422 `email_only` on other channels) and must stay out of patient notification preferences, auto-send switches, and manual sends. `booking_staff_alert` is restricted to appointment date, time, professional, catalog reason and inbox URL; `booking_confirmation` and `booking_rejection` expose the requester variables queued by `online_booking/service.py`. DB-seeded system email templates extending `base.html` or wrapping plain text in `{% autoescape false %}` are unwrapped into editable fragments on selection.

## Dependencies

`manifest.depends = ["patients", "agenda", "budget", "billing", "catalog"]`.

## Permissions

`notifications.send`,
`notifications.templates.{read,write}`,
`notifications.preferences.{read,write}`,
`notifications.push.{read,write}`,
`notifications.settings.{read,write}`,
`notifications.logs.read`,
`notifications.logs.manage` (retry failed / cancel pending; admin only by default).

## Tools exposed

Agent tool in `tools.py` (wraps `NotificationGateway`, no logic duplicated).

| Tool | Category | Wraps | Permission |
|---|---|---|---|
| `send_notification` | WRITE | `NotificationGateway.enqueue` | `notifications.send` |

Structured params only (cloud-eligible under redaction). Enqueues through
the full consent path — never bypasses `do_not_contact`. `notification_type`
is the `NotificationType` Literal, so the model is shown the nine values.
The template context comes from `service.build_manual_send_context`, the
same builder `POST /send` uses (#1181): clinic name/phone/address always,
and `appointment_*` / `budget_sent` / `budget_accepted` require
`appointment_id` / `budget_id` of this clinic and of the given patient
(otherwise an `{"error": ...}` result, nothing queued). The model's free
`context` cannot override the server-built keys.

## Events emitted

- `notification.queued` / `notification.sent` / `notification.failed` /
  `notification.delivered` / `notification.reply_received`.
- `email.sent` / `email.failed` — **legacy, dual-published** for
  `channel=email` only, for one release, so `patient_timeline` keeps
  recording email comms until it migrates to the generic events.

## Events consumed

- `patient.created` — suppresses welcome only when `send_welcome` is explicitly false; a missing flag preserves existing behavior.
- `patient.updated` — cancels pending WhatsApp drafts in the same transaction when the patient is marked Do not contact.
- `appointment.scheduled` / `appointment.cancelled`
- `budget.sent` / `budget.accepted` / `budget.reminder_sent`
- `invoice.sent`
- `gdpr.erasure.executed` is **not** subscribed. The module exposes a
  `NotificationsErasureContributor` (`erasure.py`), pulled by `gdpr`
  inside the erasure transaction: it redacts recipient, subject, body,
  template context and failure text of the patient's messages whose
  channel matches an erased category, and cancels (`skipped`) any
  queued, sending, failed or manually pending row; the dispatched row stays as the send
  audit (#546, ADR 0038). Transactional.

## Lifecycle

- `removable=False`. Even when SMTP is disabled, the queue/logs surface
  is depended on by the audit feed.

## Gotchas

- **A skip never takes the message's `dedup_key`** (#1036): it is logged
  once under `skip:<reason>:<key>`, so the send still happens once unblocked.
- **A reminder is per appointment and start time** (#1035): take the
  `dedup_key` from `tasks._reminder_key`, never from the appointment id alone.
- **The sweep reminds `scheduled` and `confirmed` visits** (#1281); the Home
  bulk action (#1587) only prepares `scheduled` ones.
- **Every reminder carries the check-in link** (ADR 0037, #1156): the sweep
  and the manual `POST /send` both set `checkin_url` from
  `tasks._reminder_checkin_url`. A manual send is not deduplicated.
- **Per-type `settings` are validated on PUT** (#1243): each entry goes
  through `NotificationTypeSettingsUpdate` (`enabled`/`auto_send` strict
  bools, `hours_before` a strict int 1..168, no explicit `null`; unknown keys
  pass through). The reminder sweep still guards rows stored before that:
  `tasks._reminder_hours_before` keeps legacy values that worked (fractional
  hours like 12.5, numeric strings like `"24"`), skips a clinic whose value is
  `null`, a bool, non-numeric or below 1, and caps it at a year. Clinics run
  in `clinic_id` order, each in its own savepoint, so one clinic's failure is
  logged and the others still get their reminders.
- **The sweep walks every clinic** (#1911): `clinic_notification_settings` is
  created lazily (first `GET /settings`), so a clinic without a row is
  reminded with the defaults (enabled, auto_send, 24 h), like
  `should_send`. The sweep never creates the row.

- **No outbound network calls during a request.** Sending is queued via
  `tasks.py` (APScheduler) so the request transaction can commit
  before the SMTP attempt.
- **Provider abstraction** lives behind `EMAIL_PROVIDER`. `console`
  prints to stdout — use it in dev. In production it is metadata-only
  and reports FAILED (#614), so a missing provider is loud but never
  claims delivery.
- **Templates are i18n-aware** (Spanish UI strings). Never hardcode
  copy in handlers — use a template.
- All bundled `budget_sent` locales show the optional custom message and the `{% if public_url %}` online-link button (suppressed when `settings.budget_public_link.enabled` is false). See `tests/test_budget_sent_email_template.py`.
- **An email subject comes from a template, never from the key** (#1204).
  A `notification_templates` row's `subject` wins; without one the email
  adapter passes `None` and `EmailService` uses the file template's
  localized `{% block title %}`. A new email template needs that block.
- **Template context that needs a query lives in `service.py`, once.**
  `budget_treatments_context(db, clinic_id, budget_id, money, locale)` builds the `treatments`
  table `budget_sent.html` renders. It used to exist twice — in
  `handlers.py` for the event-driven enqueue and in `router.py` for the
  manual send — and the copies diverged: one read `catalog_item.name`,
  which the model does not have (#527). Call the helper; do not inline
  a second loop.
- **Money in a template context is a formatted string** (#1133). Build
  `money = money_formatter(clinic, locale)` (`service.py`) with the locale
  from `resolve_patient_communication_locale` — the same rule the gateway
  picks the template by — and pass `money(amount)`, never `float(...)`.
  It is `format_currency` with `clinic.currency` and the PDFs' Babel
  locale map, so templates print `{{ total }}` with no `€` of their own.
  A key the template tests for truthiness (`discount_amount`,
  `total_tax`, `balance_due`, the reminder's `total`) is `None` when the
  amount is zero: `"0,00 €"` is truthy.
- **Appointment times are stored in UTC.** Build `appointment_date` /
  `appointment_time` with `appointment_when_context(start_time, clinic, locale)`
  (`service.py`), never `start_time.strftime(...)`: that printed UTC, an
  hour early in Madrid and a day late for evening slots in the Americas (#907).
- **Dates follow the message's locale** (#1211). Format a context date with
  `message_date(value, locale)` (a stored UTC instant: `clinic_date_label(instant,
  clinic, locale)`), with the same locale as `money_formatter`. It uses the
  PDFs' table in `core/pdf_locales.py`: `14/01/2026` in Spanish, `14.01.2026`
  in German, `2026. 01. 14.` in Hungarian. Never hard-code `%d/%m/%Y`.
- **Locale resolution order**:
  1. Patient preference (``NotificationPreference.preferred_locale``).
  2. Clinic-wide default (``clinic.settings.communication_language``).
  3. ``DEFAULT_COMMUNICATION_LOCALE`` ("es") if neither is set.
  Encapsulated in ``service.resolve_clinic_communication_locale``.
  The clinic-wide setting is owned by this module — UI lives at
  ``/settings/communications/language`` (registered via
  ``frontend/plugins/settings.client.ts``).
- **Preferences are per-patient + per-event-type.** Honour them before
  enqueueing. The types are `NotificationType` in `models.py`: a new
  `notification_type` is added there (and to the clinic `settings`
  default) or `test_every_enqueued_type_is_in_the_vocabulary` fails. An
  absent key reads as consent, which is why the write is closed (#683).
  An explicit opt-out (a type, a channel, `do_not_contact`) holds under
  `force_send`; only the clinic's `enabled` / `auto_send` gate is
  bypassable. The patient card renders the types from
  `useNotificationSettings().notificationTypes`.

## Related ADRs

- `docs/adr/0001-modular-plugin-architecture.md`
- `docs/adr/0003-event-bus-over-direct-imports.md`

## CHANGELOG

See `./CHANGELOG.md`.

## Recall timing (#1958)

The settings PUT merges `settings.recall_reminder` with the existing
entry. `recall_mode` accepts `created` (default) or `before_due`.
`days_before` is a strict integer from 1 to 60, default 14. The
`recall_reminders` module reads these keys and uses the normal gateway
for both modes. The appointment calendar has no effect on this lead.

## Calendar reminders (#1588)

Read the optional calendar through the active module registry as described in `docs/technical/creating-modules.md` and ADR 0020. The notifications module never queries schedules tables or imports the optional module.

The settings API reports `open_days_status` as `available`, `schedules_unavailable` or `no_weekly_hours`. A PUT requesting `reminder_mode=open_days` without a usable calendar returns 422. If the calendar becomes unavailable later, the sweep logs a warning and uses the saved `hours_before` without overwriting the selected mode.

The local cutoff starts eligibility. A future scheduled appointment booked after that cutoff is picked up on the next sweep, even at night. The existing per-appointment and start-time deduplication key still applies.
