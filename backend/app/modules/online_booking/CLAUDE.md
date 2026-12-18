# Online booking module

- Optional and removable; depends on agenda, schedules, patients and notifications.
- Disabled by default; v1 books for one configured professional per clinic.
- Public endpoints use a clinic identifier and never accept clinical notes.
- Staff settings and decisions require module permissions and a clinic context.
- Business logic lives in `BookingService` (pattern of `ConsentService`); routes parse input and `BookingRoute` maps `BookingError` subclasses to HTTP. Responses use `ApiResponse` / `PaginatedApiResponse`.
- The `/online-booking` reception page uses the private API and clinic timezone.
- The confirmed-request accept action uses the solid primary button style.
- Acceptance additionally checks patient and agenda write permissions.
- Accepting for a new patient requires a non-blank first name and surname, the same rule as `PatientCreate`/`PatientUpdate`; a patient without a surname could not be edited afterwards (#1044).
- Availability is that of the professional configured in the settings: their `schedules` hours, their active appointments and their live holds. Other professionals' appointments never block. Each request stores that professional (`professional_id`).
- The configured professional must stay bookable: an active user with a professional membership in the clinic (`bookable_professional`, the same check acceptance uses). Otherwise the public routes answer 404 like a disabled configuration, `reserve` refuses under the lock, and enabling the settings for them is rejected (#1100). Saving with booking disabled always works: an id that is not a professional of the clinic is then stored as NULL, never kept (#1149).
- Unconfirmed holds expire after ten minutes; confirmed slot holds end at decision or start (`live_hold`), while confirmed requests stay open for reception in the inbox (`inbox_pending`), counter, accept/reject and expiry cleanup until `start_time + CONFIRMED_GRACE` (`timedelta(days=7)` in `service.py`, #1630).
- Booking and agenda writers use the shared transaction-scoped clinic lock from `agenda.locks`.
- Acceptance may take an optional aware `start_time` (#1614): future only (422), same overlap check and 409 as the requested slot, with the request's own hold excluded. When a confirmed request's requested slot has already passed but is still within `CONFIRMED_GRACE` (#1630), `start_time` is required and must be in the future (422 if missing or past); after `CONFIRMED_GRACE` it expires (409). `BookingRequest.start_time` stays the slot the visitor asked for; `appointment_id` points to the booked one. Everything after acceptance (appointment email, quotas, buffers) reads the appointment. Never overwrite the request's `start_time` on accept.
- Booking rechecks under the lock on request, confirmation and acceptance. Request and confirmation check the request's professional; acceptance checks the professional and cabinet reception chooses (same professional or same cabinet). Agenda itself does not reject overlaps (#905); a later agenda write can still create one.
- `get_booking_branding(db, clinic_id)` returns only the saved accent and sanitised PNG. Optional consumers must check active state and `online_booking.settings` before reading. Copying does not enable public access or subscribe to updates.
- Confirm tokens are random, hashed at rest, one-use, and transmitted in URL fragments.
- Emails go through `NotificationGateway.enqueue` in the caller's transaction (types `booking_confirmation`, `booking_rejection`, `force_send`, email channel only); the core outbox delivers after commit. The module has no SMTP, outbox or worker of its own.
- Each request stores the `language` the visitor sent (`ob_0005`); the confirmation and the rejection both render in it. NULL (no language sent, or older rows) falls back to the clinic's language (#1208).
- System email templates are seeded by `ob_0003` (es, en; English copy for the other ten locales pending translation). Clinics may override them per locale.
- The confirmation link is in the queued message context until delivery; cleanup cancels unsent confirmations of closed requests.
- The installed module schedules expiry, 30-day deletion and 90-day contact erasure.
- The caller must provide a confirmation page that submits the token from the fragment.
- Expose only explicit public paths on the perimeter; never expose staff routes.
- Tests require isolated synthetic PostgreSQL, never patient data or real credentials.

- The public page is the layer's Nuxt page `/p/booking/{clinicId}` (public layout, no auth, cookie-free same-origin calls, 12 locales). ALTCHA v2 is mandatory for requests. It may be embedded in an iframe: `embed_origins` (https origins, max 10) becomes `frame-ancestors` for that route only, set by Nitro (`frontend/server/middleware/booking-embed.ts`); see `docs/technical/online_booking/overview.md` for the proxy allowlist.
- `captcha.consume` raises domain errors (`CaptchaInvalidError` 400, `CaptchaReusedError` 409); the service layer stays HTTP-free and `BookingRoute` maps them.

- Public appearance fields are configured through the permission-gated reception settings. Availability supports a bounded 31-day range; phone is required and normalized to E.164.

- Public patient routes skip staff initialization, setup status and staff module discovery. For separate public and internal hosts, set `NUXT_PUBLIC_API_BASE_URL=""` and `NUXT_API_PROXY=true`. Set `NUXT_API_BASE_URL_SERVER` to the backend reachable from Nuxt. Forward only the documented public endpoints at the perimeter. The browser uses its own origin for public booking.
- Administrators configure enabled state, professional, public URL, interval, notice, booking window and ordered bilingual reasons in settings. Never remove a reason already configured; deactivate it to preserve old requests.
- Availability accepts an optional reason ID and checks its duration; the interval controls start-time increments. Clinic closures come from schedules.
- Uploaded logos accept PNG, JPEG and WebP only: 512 KiB input, 1024×1024 maximum, no animation. Inspect format and dimensions before loading pixels and re-encode to metadata-free PNG. Only sanitized PNGs are stored and public.

- Quotas are checked under the clinic lock in clinic-local day/week boundaries. An accepted request counts on its appointment's day and not at all once that appointment is cancelled or no-show (#1310). Active contacts match normalized email or E.164 phone. Buffers are snapshotted on the request. Optional comments and names follow contact retention.
- One migration per PR: `ob_0004` holds every column of the public page (no state that never shipped).
- The public config includes the clinic name for the document title and logo accessible name. Filled controls choose black or white by WCAG contrast.
- Public booking fetches and ALTCHA/logo URLs are relative to the page origin, independent of staff `apiBaseUrl`. The page fetches on mount, not during SSR. Expose only the public booking API paths on that origin; direct development frontend access uses the enabled Nuxt API proxy.
- The settings form handles 422 validation errors inline, naming the affected field and suppressing the generic API toast.
- Patient creation during acceptance sets the generic welcome flag to false; appointment confirmation remains independent.
- Height messages target only the referrer origin when it matches embed_origins; no wildcard fallback. HTTP loopback origins are permitted in development only.

- Patient suggestions prioritize email then phone (national suffix of at least nine digits), falling back to case-insensitive trimmed first name and a whole-word surname prefix only if neither matches. Results include `match_reason`; staff must verify identity.
- Request history (#1615, `ob_0007`): `GET /requests?status=` is `pending` (default, pending inbox (`inbox_pending`), by start time), `accepted`, `rejected` or `expired`, all under `online_booking.read`. Handled lists order by decision time, newest first. `expired` is the stored status plus rows the cleanup has not marked yet (`pending_confirmation` past its deadline, `confirmed` past `start_time + CONFIRMED_GRACE`), with the same decision time the cleanup would store. `decided_by` is set on accept and reject, never on expiry. Rejected and expired rows are deleted 30 days after the decision and accepted rows lose contact data after 90 days, so the history shows what retention left (names and comment can be NULL).
- Staff alerts (#1589, `ob_0006`) are opt-in via private `staff_emails` (0–10). Only queue `booking_staff_alert` on confirmation, once per recipient under a savepoint. Never reuse the patient context. Use the clinic locale, original professional and catalog reason, and link to the first ALLOWED_ORIGINS origin plus /online-booking. The outbox sends after commit.

## Integration entry (#1548): documented contract, breaking to change

- `POST /api/v1/online_booking/integration/{clinic_id}/requests` lets a trusted integration (phone assistant, chat, call centre) leave a request with a slot the person already accepted. No staff session: the raw body is signed with the clinic's secret in `X-DentalPin-Signature` (`t=<ts>,v1=<hmac>`, `app.core.webhooks.signing`, five-minute tolerance), exactly as telephony does. Generic on purpose: nothing in it is specific to one vendor.
- Body (unknown fields are rejected, no free text): `start_time` (timezone-aware), `reason` (id from the clinic's catalogue), `contact_name`, `contact_phone` (stored as E.164), optional `contact_email`, optional `language` (`es`/`en`), `source` (`phone`, `chat` or `other`; `web` is reserved for the public form) and `external_ref` (1–64 of `A-Z a-z 0-9 . _ : -`).
- Same rules as the public form, through `reserve()` under the clinic lock: booking enabled, bookable professional, active reason, quotas, per-contact limit and a free slot (409 otherwise). No captcha and no confirmation email: the row is created `confirmed`, holds the slot, shows in the inbox and counter at once and queues the opt-in staff alert. Accept, reject, expiry and retention are the usual ones.
- Idempotent on `(clinic_id, external_ref)` (partial unique index): 201 creates; a retry answers 200 with the stored `id` and current `status` and creates nothing; the same reference with another slot, reason, source, name or phone is 409. The answer carries only `id` and `status`.
- Secret: `obk_` + `token_urlsafe(32)`, Fernet at rest in `integration_secret_encrypted`, shown once. `GET /settings/integration`, `POST /settings/integration/secret` (generate or replace; the old one stops at once) and `DELETE /settings/integration/secret` (close the entry), all under `online_booking.settings`. It is deliberately not part of `SettingsInput`: saving the settings never touches it. No secret: 404. Bad, missing or stale signature: 401.
- Limits: 240 per minute per address (process-local) before authentication; 300 signed requests per clinic and hour (`INTEGRATION_HOURLY_LIMIT`, shared PostgreSQL counter) counted only after the signature is verified, so unsigned traffic cannot use up a clinic's quota. Body capped at 4 KiB. Validation errors return field paths and messages, never the submitted values.
- `contact_email` is optional on these rows. `reserve()` matches the per-contact limit on the phone alone when there is no email; rejection skips the email (the inbox says so). Never assume a request has an email.
- `source` (`web`, `phone`, `chat`, `other`; NOT NULL, default `web`, check constraint) is returned by `GET /requests` and labelled in the inbox. Migration `ob_0008` adds `source`, `external_ref` and the secret column.
