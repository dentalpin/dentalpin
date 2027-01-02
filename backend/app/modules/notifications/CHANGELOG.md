# Changelog — notifications module

## Unreleased
- fix: `build_manual_send_context` validates that the appointment or quote is the chosen patient's, for both of its callers (`POST /send` and the copilot tool).
- feat(#1948): register the "failed messages" counter of the Home Pending card from the module (`registerPendingCounter`).
- feat(#1958): Let clinics select creation or 1–60 calendar days before the recall in the notification settings. The suggested lead is 14 days.
- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#1911): the reminder sweep walks every clinic and reads a missing `clinic_notification_settings` row as the defaults. A clinic whose staff never opened a screen loading the notification settings got confirmations but no automatic reminders.
- fix: push subscriptions use the same address validation as the webhooks (`core/webhooks/url_safety.py`), on registration and before each send.
- fix(#1913): the reminder timing sentence on the settings page (`sendPrefix`, `byHours`, `byOpenDays`, `atClinicTime`, `atClinicTimeLabel`, `fallbackToggle`, `fallbackIntro`) is translated in the eleven locales that still held English since #1588; the user manual says reminders go to scheduled or confirmed appointments.
- fix(#1915): Match patient names in the message log regardless of case and accents.
- fix(#1946): `/logs/summary` counts its `days` window from the clinic's midnight `days` days ago and returns that day as `since`; the Messages header counters set `date_from=since` (and clear `date_to`) on click, "Pending now" clears the dates. `GET /logs` reads a date-only `date_from` / `date_to` as a clinic day (pydantic read `YYYY-MM-DD` as UTC midnight, so `date_to=<today>` dropped today's rows).
- fix(#1311): cancelling an appointment that has already started, or whose patient is checked in or in the chair, no longer sends the patient a cancellation notice.
- fix(#1788): a message whose channel has no active adapter spends an attempt on every try. It used to retry for ever, take a place in every outbox batch, and go out, outdated, when the channel was reconnected.
- feat(#1727): optional `appointment_cancel_url` and `appointment_change_url` variables (email only, never WhatsApp) for appointment confirmation and reminder, built at delivery through the `online_booking` module when active (`manage_links.py`); system templates in all locales show the buttons only when present.

- feat(#1714): Attach a freshly rendered PDF to quote and invoice event emails while keeping the online quote link by default across bundled email templates and WhatsApp. Add clinic setting `settings.budget_public_link.enabled` (default `true`, no migration) with a toggle in Notification settings to blank `public_url` on quote sends, reminders, WhatsApp drafts and retries for private-network clinics.
- feat(#1588): Schedule appointment reminders by local opening days with an hours fallback for missing calendars. The sweep reads only the calendar keys, so a legacy stored `hours_before` no longer stops an open-days clinic's reminders, and the page shows the reminder as one sentence, with the fallback hours folded away but opened automatically when the stored value is invalid.
- feat(#1728): expose `booking_confirmation` and `booking_rejection` in the email template editor when `online_booking` is active, with their event variables (`confirm_url`, `expires_minutes`, `rejection_message`, clinic contact fields and appointment date/time). Both keys are email-only (non-email channels return 422 `email_only`) and stay outside patient preferences, auto-send switches and manual sends. DB-seeded system email templates that extend `base.html` or wrap plain text in `{% autoescape false %}` are unwrapped into editor-compatible fragments on selection, and custom plain-text templates render without HTML autoescaping.

- feat(#1722): add clinic setting `care_without_consent` (default `false`, migration `notif_0010`) with a toggle in Settings → Communications. When enabled, purely organizational appointment notices (`appointment_confirmation`, `appointment_reminder`, `appointment_cancelled`) bypass signed verified-consent purpose/contact-binding and WhatsApp opt-in gates while continuing to enforce `do_not_contact`, per-type opt-outs, explicit channel disables, inactive patients, missing contacts, and recipient address matching; commercial types stay unchanged. Remove optional `treatment_type` and `notes` blocks from system appointment email templates.
- feat(#M): add the patient **Messages** tab (`patient.detail.tabs`), read-only patient communication consent status endpoint and card (`GET /patients/{patient_id}/consent-status`, `notifications.preferences.read`, `PatientConsentStatusCard` in both the patient tab and message detail slideover), and the admin-only collapsible **Who can do what** role permissions matrix (`MessagesRolePermissionsCard`) on `/messages`.
- feat(#1715): add the outbound **Messages** log screen (`/messages`), reusing the #1611 detail slideover (`CommunicationMessageDetail`), with URL-synced filters (`channel`, `status`, `pending`, `skip_category=consent`, `date_from`, `date_to`, `template_key`, `patient_search`, `direction`), `patient_name` join, `/logs/summary` header counters, `/logs/failed-count` 7-day sidebar badge (`useNavigationBadges`), concrete gateway skip diagnostics in `context_data.skip_detail` / `channel_reasons`, `check_dispatch_eligibility` (pre-dispatch checks now also skip `do_not_contact`, per-type opt-outs, and disabled channels), and `notifications.logs.manage` (admin only by default) gating `POST /messages/{id}/retry` (respects consent/gateway rules, clears prior `provider_message_id`/`sent_at`/`delivered_at`, strips internal metadata keys before adapter delivery, auditable attempt reset, preserves `dedup_key`) and `POST /messages/{id}/cancel` (supports `queued`, `awaiting_manual`, and retrying `failed` rows with `attempts < max_attempts`, storing stable `cancelled_by_user:` code). No database migration required.
- fix(#1281): the automatic reminder also goes to `confirmed` appointments, not only `scheduled` ones. A visit confirmed by staff got no reminder and no check-in link. A visit already reminded by the job or the Home action is not reminded again once confirmed. A reminder sent by hand is still not counted.
- fix: send the appointment email even if calendar generation fails. Calendar attachments use the ASCII filename `appointment.ics` in every language. (#1797)
- fix(#1758): the patient's WhatsApp conversation card shows the translated message status (with a new `received` label for patient replies) and names a template message by its type ("Appointment reminder") instead of the raw status code and template key. A custom template key without a label is still shown as is.
- fix(#1766): push and SMS messages in a language other than Spanish or English (clinic language or patient preference) use the English system template. The system push and SMS rows ship in es/en only, so `get_template` found none: push was skipped as "empty body" and SMS went to the provider with no text.
- feat(#1724): let clinics opt into patient calendar files and Google Calendar links in appointment email, including cancellation files.
- fix(#1741): the SMTP settings modal takes the `console` and `disabled` provider labels (`notifications.smtp.providers.*`) and the from-name placeholder (`notifications.smtp.fromNamePlaceholder`) from i18n in every locale; they were hard-coded Spanish.
- fix(#1209): the `budget_sent` email names each treatment in the language it is sent in (patient preference, else clinic language), as the quote PDF does, instead of always in Spanish. `budget_treatments_context` takes the message `locale` and `core.i18n_names.catalog_name` an optional `locale` that wins over the shared order (then its base language); without one the order is unchanged.
- fix(#1656): no appointment confirmation is queued for an appointment booked after its start (a visit entered afterwards), and the outbox skips (`appointment_started`) a queued or retrying confirmation or reminder once its appointment has started or is checked in, in treatment or completed.
- feat(#1611): `GET /notifications/messages/{id}` (`notifications.logs.read`, clinic-scoped, 404 for another clinic) returns one message's channel, direction, recipient, template, subject, status (skip reason or error, attempts, next attempt), timestamps, trigger and content. Literal text (session, inbound, deferred drafts) is returned as is; a template send is rendered again from the stored context with the dispatch renderer and flagged `rerendered`. When that is not possible (template deleted, context erased) `content` is null with `content_unavailable_reason`. No snapshot column and no migration. `EmailService.render_templated` is the render step `send_templated` now shares with it. A new `patient.timeline.entryDetail` slot entry opens these details as a slideover from a patient timeline entry; HTML email goes only into a sandboxed iframe.

- fix: a message whose send raises (e.g. SMTP down) is marked failed and backs off again; the outbox loop read it after the rollback had expired it (MissingGreenlet), so it was retried on every tick.

- fix: the template editor's email preview can be scrolled (it was a fixed-height, non-interactive box that cut off long templates such as the budget email's treatments table) and has an **Expand** button that opens it full screen.
- fix(#1525): `NotificationGateway.resolve_patient_by_phone` (inbound WhatsApp replies) skips archived patients. An archived duplicate sharing the live patient's number used to leave the reply with no patient (no 24h window, nothing in the timeline), and a number held only by an archived patient attached the reply to the archived file.
- fix(#1532): the settings page loads only channels in `available_channels`: a WhatsApp/SMS manual channel or preferred channel stored before the channel was disconnected is dropped (preferred falls back to email), so saving the page no longer fails with 422.
- feat(#1587): Preview and prepare clinic-scoped appointment reminders from Home.
- fix(#1529): the outbox skips (`appointment_inactive`) a queued or retrying appointment confirmation or reminder whose appointment is cancelled or no-show, instead of sending it after the cancellation notice.
- Remove the unused `NotificationService.require_verified_consent` helper after intake enrollment moved to administrative review (#1524).

- feat(#1593) Add the online booking receipt with optional clinic phone to the email template editor when online booking is installed.
- fix(#1445): Honor the appointment scheduled event’s patient-notification opt-out.
- fix(#1580): Insert optional fields with a condition that keeps zero values and renders missing or null values as empty text. Identify a missing variable in validation feedback.

- fix(#1243): validate the per-type settings on PUT (`hours_before` an int 1..168, strict bools, 422 otherwise); the reminder sweep skips a clinic with an unusable stored value and isolates each clinic in a savepoint, so one clinic can no longer stop reminders for the others; the settings page no longer saves a cleared hours-before field as 0.
- fix(#1280): a message left in `sending` by a restart mid-send is put back to `failed` after 30 min by the new `notifications_stuck_reaper` job and retried (attempt kept, `max_attempts` respected). A row stuck over 24 h is failed for good instead of retried.
- feat(#1589): expose the online booking staff alert in the email editor with a separate variable list.
- Prepopulate editable email defaults and compose custom email fragments inside the shared clinic layout in both preview and delivery (#951). Legacy full HTML documents keep their original layout.
- Honor the patient creation event’s optional welcome notification flag.
- fix(#1583): Reuse the email address formatter for dispatch, manual WhatsApp text and sample data. Keep the original outbox context and email footer unchanged.

- feat(#1597): Preview and save an optional clinic logo and accent for shared email layouts. Copy online booking branding when available. Informational callouts match the accent contrast. Mail embeds an optimised PNG of at most 64 KiB without a public URL.

- fix(#1231): the patient conversation reply box ignores Enter while a reply is still sending, so a double Enter no longer sends the WhatsApp message twice.
- fix(#1211): dates in patient emails and WhatsApp texts (appointment, budget, invoice, reminder) follow the message's locale through `message_date` / `core/pdf_locales` (`14.01.2026` in German, `2026. 01. 14.` in Hungarian) instead of a fixed `dd/mm/yyyy`. Spanish output is unchanged.
- fix(#1205, #1206): every locale's `budget_sent` email shows the Send dialog's custom message (8 locales, Spanish included, dropped it) and a button to the public quote page (`public_url`), so the patient can open, accept and sign the quote from the email.
- fix(#1599): Describe each event without promising email delivery. Update every base locale and cover regional inheritance without changing channel routing.
- fix(#1207): appointment reminder email now shows the check-in button in pt-BR, and labels it in Arabic, Hindi, Tamil and Telugu instead of English.
- fix(#1204): emails with no template subject use the file template's localized title instead of "Notificación: <template_key>".
- fix(#1181): the copilot's `send_notification` builds the same template context as `POST /send` (shared `build_manual_send_context`): clinic details always, and appointment/quote types require an `appointment_id` / `budget_id` of the clinic and patient instead of going out with blank dates and amounts.
- fix(#1156): a reminder sent by hand (`POST /notifications/send`) now carries the day-valid `checkin_url`, like the sweep; removed the unused `tasks.send_single_reminder`.
- fix(#1579): Restore manual WhatsApp templates without losing their text, even after an invalid edit. Keep provider mappings and prepared drafts intact.
- fix(#1154): the appointment_cancelled, budget_sent, budget_accepted and budget_reminder contexts carry `clinic_address` for the email footer.
- fix(#1153): the email footer ("This email was sent by <clinic>") is written in the email's language for every locale instead of always in Spanish (`base.html` keys it on `locale`; `footer_sent_by` still overrides it, and custom DB templates now receive `locale` too). The welcome email shows the opening-hours box only when `clinic_hours` is given, instead of an invented "Monday to Friday, 9:00 - 20:00".

- fix(#1133): quote and invoice emails format amounts with `format_currency` in the clinic's currency and the message's locale (no more raw floats or hard-coded `€`); the `invoice.sent` handler no longer crashes on the removed `Invoice.balance_due` column, so invoice emails queue again
- fix(#1136): a DB template lookup for a regional locale falls back to its base language (`pt-BR` -> `pt`), clinic rows before system rows, so pt-BR clinics get the seeded pt templates instead of a FAILED "Template not found" send. WhatsApp provider templates and the create duplicate check stay exact.
- fix(#1115): automatic `budget.reminder_sent` milestones are queued at most once per budget and milestone (`dedup_key`).

- fix(#1036): a repeated skip is logged once per message and reason, without using up the send, and a patient's thread returns its newest messages instead of the oldest 200.
- fix(#1035): the reminder's dedup key follows the start time, so a rescheduled appointment is reminded for its new time.
- fix: `dispatch_outbox` re-reads each row `FOR UPDATE SKIP LOCKED` in `_dispatch_one` and skips it when it is no longer due. The batch lock taken by the initial select is released by the first commit, so a concurrent tick could send the remaining rows of the batch a second time.

- fix(#965): `resolve_patient_by_phone` links a patient only when exactly one matches. A number shared by several patients raised `MultipleResultsFound` (identical strings) or returned an arbitrary one (suffix match); it now resolves to `None`, as telephony's caller match does.
- Add a clinic template editor for email and manual WhatsApp with a variable picker, synthetic preview, server-side validation and per-language restore (#950).

- fix(#922): the "budget accepted" message dates the acceptance on the clinic's calendar (`clinic_date_label`). It printed the UTC day of `updated_at`, so an evening acceptance in a UTC-6 clinic said the next day.

- Add verified destination and appointment-reminder consent checks for patients whose consent is managed by verified evidence (`notification_preferences.verified_consents`), with transactional cancellation of pending delivery. The destination fingerprint is a plain patient-scoped SHA-256, so rotating `SECRET_KEY` does not affect delivery. A manual WhatsApp consent change for such a patient raises `ManagedConsentError` (409).

- fix(#907): appointment confirmation, cancellation and reminder messages print the appointment's date and time on the clinic's clock. They formatted the stored UTC value, so a Madrid patient booked for 10:00 was told 09:00, and an evening appointment in the Americas showed the next day. `appointment_when_context` in `service.py` builds both keys for the handlers, the reminder jobs and the manual send.

- Add optional adapter hooks for affirmative WhatsApp consent, recipient
  normalization and session support. Retain and label deferred drafts,
  and cancel pending drafts when the patient revokes contact permission (#875).

- Support deferred delivery (`awaiting_manual`), adapter-specific provider
  template requirements, and explicit per-clinic adapter selection (#874).

- fix(#838): the SMTP settings form declares `method="post"`, so a submit before the page has hydrated can't put the SMTP password in the URL.
- fix: the send side is keyed by the same closed vocabulary as the
  preferences (#683). `POST /send` and the `send_notification` agent tool
  type `notification_type` as `NotificationType`, so a misspelt type
  answers 422 (the tool's schema now lists the nine values). It used to
  queue, answer success, and fail only at dispatch with "Template not
  found", after the per-type opt-out had been checked against a key no
  patient could have set.

- fix: turning a patient's email off no longer blocks their WhatsApp,
  SMS and push notifications. The consent gate read `email_enabled` as
  a global opt-out (a leftover from when email was the only channel), so
  every unforced send (`appointment_confirmation`,
  `appointment_cancelled`, `welcome`, `budget_accepted`,
  `budget_reminder`, `recall_reminder`) was skipped as `patient_opted_out` for a patient who had only declined
  email. Each channel toggle now opts out of its own channel, as the
  patient card says. With no other channel left, the skip reads
  `no_viable_channel`, the same as a forced send.

- fix(#683): a patient's per-type opt-out now holds under `force_send`.
  The gateway checked it only inside the non-forced branch, and the
  appointment-reminder cron, the manual reminder and the staff budget and
  invoice sends all pass `force_send=True`, so an `appointment_reminder`,
  `budget_sent` or `invoice_sent` opt-out never applied. Like
  `do_not_contact` and the channel toggles, it now blocks every send;
  `force_send` still bypasses the clinic's `enabled` / `auto_send` gate.
- feat(#683): the patient card's notification preferences list one switch
  per notification type under the channel switches, from the same list
  the clinic settings page renders. A switch writes one key (the PUT
  merges). A backend test keeps that list equal to `NotificationType`.

- fix(#683): a patient's per-type opt-out is keyed by a closed
  vocabulary. `NotificationType` (`models.py`) lists the nine types the
  product enqueues; `PUT /preferences/patient/{id}` answers 422 for any
  other key, where a misspelt one used to return 200 and never block
  anything (an absent key reads as consent). The PUT merges
  `preferences` into the stored dict instead of replacing it, and the
  default record now carries all nine types (`budget_reminder`,
  `recall_reminder` and `invoice_sent` had no key). A test keeps every
  `notification_type="..."` call site and the clinic defaults inside the
  vocabulary.
- fix(#768): every `SELECT … FOR UPDATE` in this module now re-reads the locked row (`populate_existing`). A locking select on a row already in the session returned the cached instance with its pre-lock values. A guard test now enforces this across the tree.

- fix(#765): `GET`/`PUT /preferences/patient/{id}` and
  `POST /conversations/{id}/reply` answer 404 unless the patient is the
  caller's clinic's. An unknown id hit the patients FK
  (500), and another clinic's patient got a row here. Concurrent first
  reads no longer 500: the loser of the
  `uq_notification_pref_clinic_patient` race reads the winner's row.

- fix: notification handler row reads now scope their appointment, patient, budget and invoice lookups by the event payload's clinic. Defence in depth; a payload whose clinic did not own the row was still resolved by id alone and could enqueue for the wrong clinic.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix(#614): production with `EMAIL_PROVIDER=console` (or unknown)
  boots normally but delivers nothing loudly - resolving the provider
  logs an ERROR, the console provider writes metadata-only lines (masked
  recipient, no subject/body/names) and reports sends as failed so the UI
  stops claiming delivery. `EMAIL_ENABLED=false` is a real opt-out: the
  send path returns SKIPPED without resolving the per-clinic provider or
  touching the network, and the gateway records SKIPPED as a skip (no
  retry, no `notification.failed`) instead of collapsing it into a
  failure. The public demo runs production, so it reports those sends as
  failed too.
  `.env.prod.example` documents the SMTP section.
- feat(#480, ADR 0037): the appointment reminder sweep mints a
  `source=reminder` check-in token (valid until the end of the
  appointment's clinic-local day) and passes `checkin_url` into the
  reminder context; the email templates render it as a button when
  present (de/fr/it/pt/hu/pl translated; ar/hi/ta/te English fallback).
  A missing public origin degrades to a link-less reminder instead of
  failing the sweep. No new dependency: `notifications` already
  depends on `agenda`.
- feat(#546, ADR 0038): expose a `NotificationsErasureContributor` instead of
  subscribing to `gdpr.erasure.executed`; `gdpr` pulls it inside the
  erasure transaction. Same redaction (recipient, subject, body, template
  context, failure text; unsent rows cancelled) and the contributor
  reports its own coverage row. Transactional.
- feat(i18n): Hindi (`hi`) locale for the module's frontend layer; Hindi option in the clinic communication-language picker.
- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- feat(i18n): Telugu (`te`) locale (`notifications-te.json`) and Telugu (తెలుగు) in the clinic communications-language picker.
- feat(#509): communication-language picker offers both Português (Portugal) `pt`
  and Português (Brasil) `pt-BR`.

- fix(#527): a manual `budget_sent` send no longer raises
  `AttributeError`. `router.py` read `catalog_item.name`; the model has
  no such attribute, only a per-locale `names` dict — and because
  `budget_items.catalog_item_id` is a non-nullable FK with no
  `ON DELETE`, the `else "Tratamiento"` branch that would have survived
  is unreachable, so *every* budget with lines hit it. #287 fixed the
  identical block in `handlers.py` and left this copy behind.
- perf(#527): both copies fetched one catalog row per budget line. The
  shared `budget_treatments_context()` they now call resolves every name
  in a single `IN` query — a treatment plan commonly carries 5-30 lines.

- feat: `العربية` in the clinic communication-language selector (templates
  from #426 by @dev-7aider).
- fix(#63 maintainer review): `notif_0008` seeds system push templates
  (title + body, es/en, one per notification type, `smg_0002` shape) —
  without a `channel='push'` row every template-kind push failed at
  dispatch with "empty body"; manual send (`POST /send`) accepts
  `channels: ["push"]` (the recipient pre-check knew only phone/email);
  `test_clinic_channels_sms_fallback_order` pins VAPID unset so a
  configured runner no longer appends `push` to the expected order.
- fix(#63 review round 3): dropped the `ImportError` fallback (plain
  top-level `webpush` import, no runtime branch); `_fit_payload`
  re-serialises with `ensure_ascii=False` (accented bodies stay under
  the 3990-byte cap) with a regression test; cross-clinic HTTP test
  now asserts B's row is invisible/untouchable from A; sign-path
  test runs the real `webpush_async` (only HTTP stubbed) to cover
  `Vapid.sign`; token minting documented as API-only (en+es);
  `push-sw.js` moved into the module layer `frontend/public/`.
- fix(#63 review round 2): cached `Vapid` instance (PEM strings fail
  deserialization); schema-level `https://` validators; hard
  `webpush` import; atomic single-use redeem returning
  `{subscribed: true}`; budget-mirror rate limits on the public
  router; 3990-byte wire cap; SW ready-gate + payload URL
  forwarding; HTTP cross-clinic + pruning-isolation tests.
- fix(#63 review): patient subscribe flow end to end — staff-minted
  single-use tokens (`notif_0007`, 24 h expiry) redeemed by the
  browser at `/p/push/<token>` (public page + `push-sw.js` service
  worker, auth middleware exemption); async `webpush_async` send
  (10 s timeout, 24 h TTL, 4 KB cap); `https://`-only endpoints;
  settings-backed VAPID; `push:<n>` log recipients; top-level
  `webpush` import with `status_code` pruning; model/migration index
  parity; unused TS permission mirror dropped; cross-clinic tests.
- fix: the "connect WhatsApp" / "configure SMS" hints on the settings page
  link to `/settings/integrations/<page>` (the registry route); the bare
  `/settings/<page>` form 404s.

- feat(#231 PR2): SMS in the UI. `sms` joins the `NotificationChannel`
  union, `CHANNEL_ORDER`, and the settings page (preferred select +
  manual checkbox + unconfigured hint, all gated by adapter
  availability); new `PatientNotificationPrefs` card on the patient
  summary (email/WhatsApp/SMS opt-out toggles over the preferences
  API). Host locale keys added in all 9 languages.

- feat(#231 PR1): SMS channel core support. `Channel.SMS` enum;
  `_resolve_channel` SMS branch (destination = patient E.164 phone,
  `sms_enabled` opt-out honoured even on force_send, text-only so both
  template and session kinds resolve); `sms` in the ordered
  preferred/fallback channel list (replaces the hardcoded
  email/whatsapp pair); per-clinic `sms_daily_limit` (default 100/day,
  skips with `sms_rate_limited`); `sms_enabled` + `sms_opt_in_at` on
  preferences and `preferred_channel` accepting `sms`
  (`notif_0005_sms_channel`). An exhausted cap falls through to the
  next channel in the order (fallback) and only skips with
  `sms_rate_limited` when nothing else is viable; inbound rows never
  consume the cap; `sms_daily_limit` is echoed back by `/settings`.
- feat: WebPush channel (T6) — `PushAdapter` + `notification_push_subscriptions`
  table (`notif_0006`, chained on the SMS `notif_0005`) + `push_enabled`
  preference + `push.read`/`push.write`
  permissions + subscription endpoints + VAPID public-key endpoint. One VAPID
  pair per deployment (`DENTALPIN_VAPID_PRIVATE_KEY`, env only). Dead
  endpoints (410/404) prune on send. Browser service worker is a follow-up.
- fix(#326): the SMTP onboarding rule carries `permission: 'notifications.settings.read'`.

- refactor(#126): budget_sent treatment names resolve through the shared `app.core.i18n_names.catalog_name` helper (was es → en → first value).

- feat(#343): patient communications in German, Hungarian, Polish and Italian — full email-template sets under `backend/templates/email/{de,hu,pl,it}/`, the clinic communication-language gate and pickers extended to all 9 UI languages, and parity gaps in existing locales filled (`en` verifactu `.txt` bodies, `invoice_sent` for es/fr/pt). A parity test now pins every locale to the same template set.

- feat(#334): Hungarian (hu) locale for the module's frontend layer.

- fix(#325): the built-in EmailAdapter registers from `on_activate()` instead of at import in `channels/registry.py` (ADR 0020); activation order still guarantees email precedes vendor channels.

- feat(i18n): Arabic (ar) locale for the module's frontend layer.
- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).

- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- feat(#287): clinic-wide channel configuration — `preferred_channel`, `fallback_enabled`, `manual_channels` on clinic_notification_settings (migration notif_0004) with `available_channels` computed from the adapter registry; the gateway resolves auto-sends as preferred→fallback instead of per-type channel lists; missing preference rows no longer block WhatsApp (opt-out, bug 11); manual `POST /send` accepts `channels` and no longer 400s phone-only WhatsApp sends; every contact guard is email-OR-phone; the broken 7/14-day budget reminder actually sends (new `budget_reminder` handler + templates); skip rows carry the real channel; Settings page grew a Channels card; the type table gained invoice_sent/budget_reminder/recall_reminder.

- fix(#287): an explicit `whatsapp_enabled=False` opt-out blocks WhatsApp even under `force_send` — same contract as `email_enabled` (the reminder cron and staff Send buttons pass `force_send` and must not override a recorded opt-out); missing rows still don't block.

- feat(#287): `settings.read` granted to dentist/assistant/receptionist so every manual-send surface can read the clinic channel config and render its channel buttons (write stays admin-only).

- feat(#207): `GET /notifications/channels` reports which channels are configured for the clinic (each adapter's `supports`); the patient-summary WhatsApp conversation card hides until the channel is actually available instead of offering a reply box that can only 409.

- feat(#131): German (de) locale for the module's frontend layer.

- feat(#144, #132): Polish (pl) and Italian (it) locales for the module's frontend layer.
- fix(#184): type-check clean — per-type settings read/written through typed helpers (`settingsFor()`, generic `updateLocalSetting`) instead of casts; `UModal :ui.width` is `content` in Nuxt UI v4.
- fix(#183): the six event handlers are transactional (ADR 0019) and no longer fire `asyncio.create_task` at a fresh session. That task raced the request's commit, and lost for `patient.created`: the patient row was invisible, so the **welcome message was never queued**. Each body runs in a savepoint — queueing must not be able to fail the appointment it announces.
- refactor: `NotificationGateway.enqueue` flushes instead of committing; the session's owner (`get_db`, or the scheduler job) commits.
- feat(onboarding): optional getting-started rule `smtp` — suggests configuring the email sender.

- i18n: add Tamil locale (`notifications-ta.json`) with full UI coverage.

- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- fix(ui): surface the API error instead of a generic toast in the settings, SMTP and manual-send composables.
  `catch {}` discarded the server's message, so any failure read as
  "Error" with no way to tell what went wrong. Now via
  `errorMessage()` / `errorDetail()`.

- i18n: add Portuguese locale (`notifications-pt.json`) with full UI coverage.

- i18n: add French locale (`fr.json`) with full UI coverage.

- feat(conversation): inbound replies + bidirectional WhatsApp (Phase 2A,
  ADR 0017). ``communication_messages`` gains ``direction`` (outbound/inbound)
  and ``body_text``; it is now the full per-patient thread (Alembic
  ``notif_0003``). New gateway methods ``record_inbound_reply`` (idempotent,
  opens the 24h window via ``last_inbound_at``, publishes
  ``notification.reply_received``) and ``resolve_patient_by_phone``. The
  channel resolver allows free-form (``message_kind="session"``) WhatsApp only
  inside the 24h window. New conversation API (``GET /conversations/{patient_id}``,
  ``POST /conversations/{patient_id}/reply``) + ``ConversationThread`` card on
  the patient summary. New ``NotificationService.upsert_provider_template``
  public seam so vendor modules can register HSM template mappings.

- feat(multichannel): turn the email-only module into a channel-agnostic
  gateway. New ``channels/`` package (``ChannelAdapter`` protocol,
  ``OutboundMessage``/``AdapterResult``, idempotent ``channel_registry``,
  built-in ``EmailAdapter``). Vendor modules register adapters at import
  time. See ADR 0016.
- feat(outbox): ``gateway.NotificationGateway.enqueue`` persists a ``queued``
  row (no network in-request) and a ``dispatch_outbox`` scheduled job
  (every 45s) sends with ``FOR UPDATE SKIP LOCKED`` + exponential backoff.
  ``do_not_contact`` is now a hard block on every channel.
- refactor(models): ``email_logs`` → ``communication_messages`` (outbox +
  audit in one table, ``channel``/``attempts``/``next_attempt_at``/
  ``dedup_key``/delivery timestamps); ``email_templates`` →
  ``notification_templates`` (``channel`` + ``provider_template_name`` for
  WhatsApp HSM); per-channel WhatsApp opt-in on ``notification_preferences``;
  new generic ``clinic_channel_settings``. Alembic ``notif_0002`` (data
  preserved, ``channel`` backfilled to ``email``).
- refactor(send-path): handlers, the reminder cron, and the manual-send
  route now ``enqueue`` instead of sending synchronously; the reminder
  dedup moved from a ``context_data["appointment_id"]`` scan to a
  ``dedup_key`` unique index. Removed the dead ``send_notification``/
  ``create_log`` service methods.
- feat(events): ``notification.queued/sent/failed/delivered/reply_received``.
  ``EMAIL_SENT/FAILED`` are dual-published for ``channel=email`` for one
  release so ``patient_timeline`` keeps working unchanged.
- feat(agents): ``tools.py`` exposes ``send_notification`` (WRITE) wrapping
  the gateway; respects consent, never bypasses ``do_not_contact``.
- refactor(scheduler): declare the ``appointment_reminders`` interval job
  via ``get_scheduled_jobs()`` instead of being imported by name in
  ``app/core/scheduler.py``.
- refactor(types): drop the ``as unknown as Record<string, unknown>`` cast pattern (4 sites) in ``useNotificationSettings`` now that ``useApi`` accepts ``object`` payloads.
- fix(isolation): declare ``catalog`` in ``manifest.depends`` — the
  email-template handlers and the preview endpoint already imported
  catalog models to render line items. The dependency was real,
  just undeclared. ``KNOWN_VIOLATIONS`` allowlist trimmed
  accordingly.
- chore(events): subscribe via ``EventType.X`` constants instead of
  string literals — the events were already registered in the enum,
  the handler dict was the last drift site.
- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).

## 0.1.0 — initial

- Email templates, per-patient preferences, SMTP/console providers.
- APScheduler-backed sending queue (`tasks.py`).
- Subscribes to 6 events across patients, agenda, budget, billing.
