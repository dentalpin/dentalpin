# Changelog

## Unreleased
- feat(#1949): show "Add to my calendar" on `/p/booking/manage/{clinicId}` for open and late appointments when the clinic enables `appointment_calendar.enabled`. The existing `meta` endpoint returns the Google Calendar link and the email event as `calendar.google_url` and `calendar.content` in the selected language. The browser downloads the content as `appointment.ics`. The event includes the clinic's contact details and visit times, with the same UID, organizer and revision as the attachment. No clinical or patient data, migration, new route or permission.
- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(i18n): on phones the public booking page shows one-letter weekday names in Persian and Arabic. These languages have no short names, and the full ones overlapped in the week row.
- feat(#1728): make the `booking_confirmation` and `booking_rejection` requester email templates editable from Settings → Communications → Templates (email-only, using the variables passed by `_queue_email`). Clinic overrides take precedence at dispatch time and can be restored to the `ob_0003` system defaults.
- fix(#1832): a GDPR erasure now blanks `contact_email` / `contact_phone` (to `NULL`) on the requests accepted for the erased patient and redacts the `booking_confirmation` email sent for them (matched by its `dedup_key`; the row has no `patient_id`, so the `notifications` contributor never reached it), and the erasure coverage lists an `online_booking` row. They used to keep both.
- feat: calendar of free times when reception accepts a request. New `GET /requests/{id}/free-slots?professional_id=&from_day=&days=&duration_minutes=&cabinet_id=` (`online_booking.write`, `days` 1–42) returns the free start times of the chosen professional: their opening hours and absences from the schedules module, minus their appointments, the chosen cabinet's appointments and the other live holds, using the request's buffers. The public booking window, minimum notice and quotas do not apply (reception decides). The accept form shows a month calendar (days with free times in green, closed days dimmed) and the free times of the selected day; picking one fills the date and time fields, which stay editable. No migration.
- feat(#1548): entry for trusted integrations. `POST /integration/{clinic_id}/requests` accepts a request with a chosen slot from a phone assistant, chat or call centre, signed with a per-clinic secret in `X-DentalPin-Signature` (the telephony scheme). Email is optional, unknown fields are rejected, and the same rules as the public form apply through `reserve()`; there is no captcha or confirmation email and the request is created `confirmed`, so it reaches the inbox at once. `external_ref` makes retries safe (200 with the stored request, 409 if slot, reason, source, name, phone, email or language differ). The secret is generated, replaced and revoked under `online_booking.settings` (`/settings/integration`, shown once, encrypted at rest). Rate limited per clinic (300 signed requests per hour). `GET /requests` returns `source` and the inbox labels requests that did not come from the public page; rejecting a request without email warns that no message is sent. Migration `ob_0008` adds `source` (existing rows `web`), `external_ref` (unique per clinic) and `integration_secret_encrypted`.
- fix: `reserve()` no longer assumes a contact email when checking the per-contact active limit (it matched `contact_email.lower()`); without one it matches the phone only.
- fix(#1764): a patient created when accepting a request keeps the request's `language` as their notification language (`NotificationPreference.preferred_locale`) and `preferred_language`, so the appointment confirmation and later messages use the language they booked in instead of the clinic's. Existing patients and requests without a language are unchanged.
- feat(#1727): patient links to cancel or change an appointment from the confirmation and reminder emails. Stateless signed token per appointment (`APPOINTMENT_LINK_SECRET_KEY`, optional at boot, min 32 chars when set, forwarded in production and Coolify Compose; in the URL fragment, verified with `require_aud=True`, version hashed from `start_time` so confirming keeps links valid while `MANAGEABLE` rejects cancelled/no-show/completed), public `POST .../appointment/{meta,cancel,change}` (`manage_change` locks the clinic before resolving the token), page `/p/booking/manage/{clinicId}`, settings `manage_links_enabled` (default off), `manage_min_notice_hours` (default 24, with reminder-timing guidance and read-only `manage_links_signing_configured` warning when the server cannot sign links), and `replaces_appointment_id` on requests: accepting a change request cancels the old appointment in the same transaction when accepted for the same patient. Migration `ob_0009`. Acceptance refreshes the replaced appointment under its row lock before applying the cancellation. See ADR 0044.
- feat(#1630): allow reception to accept or reject a confirmed request whose requested slot has already passed within a 7-day grace window (`CONFIRMED_GRACE = timedelta(days=7)` in `service.py`). The pending inbox (`inbox_pending`), `/requests/count`, `handled_filter("expired")`, `decision_time()`, `reject()` and the periodic cleanup all share the single `start_time + CONFIRMED_GRACE` rule, while `live_hold` keeps `start_time > now` so past-slot requests stop counting against holds, quotas and `active_patient_limit` (`pending_confirmation` keeps its `confirmation_deadline`). Accepting a past-slot confirmed request requires a future `start_time` (422 if omitted or past) and keeps the requested slot on the request. The inbox marks such rows with a "Requested time has passed" badge and leaves the accept form's date/time inputs empty and required. No migration.
- fix: the handled-requests history (#1615) shows and links an accepted request's booked time (`appointment_start_time`); a request accepted at another time (#1614) showed the asked-for slot and opened the agenda on that day.
- feat(#1614): accepting a request can set another date and time. `POST /requests/{id}/accept` takes an optional timezone-aware `start_time` (future only, 422 otherwise); omitted keeps the requested slot. The overlap check and clinic lock are the usual ones (409 on conflict) and the request's own hold is released. The request keeps the slot that was asked for; the appointment holds the final time, so the patient's appointment email, quotas and buffers follow it. No migration. The accept form shows date and time fields prefilled with the requested slot and "Requested: ..." when changed.
- feat(#1615): history of handled requests. `GET /requests` accepts `status=pending|accepted|rejected|expired` (default `pending`, unchanged) and the inbox gains Pending, Accepted, Rejected and Expired tabs. Handled lists are newest decision first and return `decided_at`, `decided_by_name`, `rejection_message` and `appointment_id`. Migration `ob_0007` adds `decided_by` (nullable FK to `users`, `SET NULL`), set on accept and reject.

- fix(#1581): Keep public booking independent of the staff API host. Skip staff initialization and module discovery on the existing public patient routes while retaining setup checks elsewhere.

- fix(#1582): suggest existing patients by international or national phone and, as a fallback, by name; label match reasons and prefill search.
- feat(#1589): notify up to ten staff addresses separately after a request is confirmed. Migration `ob_0006` adds the opt-in list and editable email templates. Set the first `ALLOWED_ORIGINS` entry to the staff application origin.

- refactor(#1329): the public booking page sets `dir` from the active locale's `dir` in `nuxt.config.ts` (rtl for `ar` and `fa`) instead of `locale === 'ar'`; Arabic is unchanged and the language picker list stays as it is.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- feat(#1593) Allow clinics to skip the email confirmation step or set its window to 10–1440 minutes. Public requests return their status. The page and system email show whole hours when exact, otherwise minutes. The page localizes units and the position of the requested time. The direct receipt and public page explain that the requested appointment still needs review, offer the clinic phone when available and describe the follow-up email. A skipped informational receipt leaves the request confirmed. Direct requests notify configured staff immediately and follow the same seven-day inbox grace period as requests confirmed by email. Migration `ob_0010` keeps existing clinics on the ten-minute flow.
- fix(#1310): booking quotas count an accepted request on its appointment's day and drop it once the appointment is cancelled or no-show
- **Deployment change:** public booking now uses the page origin for API, ALTCHA and logo. Split frontend/API deployments must forward the public booking API routes on the page host or enable the Nuxt API proxy. Development and Coolify Compose enable that proxy.
- fix: identify invalid settings fields when the server returns a validation error.
- fix: avoid the generic patient welcome message when creating a patient during booking acceptance.
- fix: improve public booking contrast, accessible names, disabled-state guidance and expired-link recovery; translate accentColor in ten locales.
- feat: report framed booking page height only to explicitly allowed parent origins; allow loopback HTTP URLs only in development.
- feat(#1597): Expose a read-only clinic design snapshot to authorised email settings and share the raster sanitizer with core. The public page and upload contract are unchanged.
- fix(#1211): booking emails date the slot in the requester's language (or the clinic's) instead of a fixed `dd/mm/yyyy`.
- fix(#1226): the logo field in the public page settings is labelled "Logo" and its button reads "Upload PNG, JPG or WebP" (new `onlineBooking.logo` key in all twelve locales) instead of repeating one text as label and button.
- fix(#1208): the rejection email uses the language the visitor booked in, stored on the request (new nullable `language` column, migration `ob_0005`); older requests fall back to the clinic's language.
- fix(#1149): booking settings can be saved with booking disabled after the assigned professional left the clinic; a non-member professional id is stored as NULL.

- fix(#1100): the public page answers 404 and `reserve` refuses when the configured professional is inactive or no longer a professional member of the clinic; enabling settings for an inactive user is rejected.
- fix(#1101): public availability checks the booking window in the clinic timezone before resolving hours, so a day far outside it (e.g. `9999-12-31`) answers an empty list instead of a 500.
- fix(#1044): accepting a booking for a new patient now requires a surname, matching the patients schema, so the created patient can be edited afterwards.
- Serve the public booking page from the application itself: Nuxt page `/p/booking/{clinicId}` in the module layer (public layout, no auth, cookie-free same-origin API calls, twelve locales, ALTCHA, honeypot, branding, confirmation landing).
- Let a clinic embed the page in an iframe on its own website: new `embed_origins` setting (https origins) applied as `frame-ancestors` for that route only; new `privacy_url` setting (the form cannot be sent without it).
- `captcha.consume` raises `CaptchaInvalidError` (400) / `CaptchaReusedError` (409) instead of `HTTPException`; `BookingRoute` maps them.
- Single migration `ob_0004` for the whole public-page feature; no `logo_url`, `logo_content_type` or `logo_sanitized` columns and no re-sanitising step.
- Expose the request's `professional_id` in the inbox so reception pre-selects the configured professional on acceptance; when only a full contact name exists, splitting for "Create patient" puts everything before the last space in the first name.
- Answer with `ApiResponse` / `PaginatedApiResponse` like the rest of the API; the inbox now returns `total`, `page` and `page_size` instead of `has_more`, and the reception page and navigation badge read the typed responses.
- Move the create, confirm, accept and reject flows (and settings, inbox and suggestions) from the router into `BookingService`, following `ConsentService`; routes only parse input and domain errors (`BookingError` subclasses) map to HTTP in `BookingRoute`.
- Scope availability to the configured professional: their `schedules` hours, their active appointments and their live holds. Other professionals' appointments no longer block a slot, and each request stores the professional it was made for (`professional_id`).
- On acceptance, recheck overlaps for the professional and cabinet reception chooses (still under the shared `agenda:clinic:` lock; the hard overlap check stays in this module, #905).
- Share the agenda clinic lock and recheck conflicts on request, confirmation and acceptance.
- Configure per-reason buffers, daily and weekly quotas, per-contact active limits, all counted for the configured professional only, optional patient questions and a post-request redirect.
- Count quotas, per-contact limits and buffers for the configured professional only: other professionals' holds, accepted requests and appointments no longer use quota or widen blocked time.
- Group booking settings and provide an image preview, color picker and notice units.
- Restrict uploaded logos to bounded static PNG, JPEG or WebP images and re-encode them without metadata; serve only sanitized PNG with cache validators and restrictive security headers. External logo URLs and SVG are unsupported.
- Configure public booking rules and bilingual, ordered visit reasons in the administrator panel; check and hold the complete duration for each reason.
- Store a size-limited validated clinic logo and expose it on a public, clinic-scoped image route; reuse clinic schedule closures.

- Render the reception accept action with the primary button style.
- Highlight available dates by week and group times by morning and afternoon. Require a validated international or Spanish phone number.
- Configure public page logo, color and bilingual text from reception settings; show the requested time in confirmation and email.

- Add a standalone static public booking and confirmation widget and clinic-bound, single-use ALTCHA v2 challenges. Public request clients must now provide an ALTCHA solution.

- Reception chooses professional, optional cabinet and duration, with per-reason defaults and conflict rechecks; patient contact fields are prefilled and matching contacts suggested.
- Show a permission-scoped count of confirmed pending requests in navigation.

- Refresh locked rows before evaluating request decisions or dispatch state.

- Queue confirmation and rejection emails with the core notifications gateway (`NotificationGateway.enqueue`) inside the request transaction, so a rolled-back request sends nothing; the gateway outbox delivers after commit.
- Add the `booking_confirmation` and `booking_rejection` email types with system templates seeded by `ob_0003` for es and en (informal "tú", no medical data). The ten other locales (ar, de, fr, hi, hu, it, pl, pt, ta, te) hold English copy pending translation.
- Remove the module's own SMTP delivery, encrypted mail outbox and worker; a confirmation still queued when its request is no longer pending is cancelled by the cleanup job.

- Add paginated reception inbox with explicit patient selection, acceptance and rejection.
- Exclude expired requests from the inbox and refuse decisions after expiration.

- Add optional, disabled-by-default online booking requests for one clinic calendar.
- Add transaction-scoped booking locks and recheck active agenda appointments.
- Add expiring confirmation tokens, reception decisions and retention cleanup.
- Add shared pseudonymous abuse counters.
- Document the booking and agenda overlap responsibilities in issue #905.
