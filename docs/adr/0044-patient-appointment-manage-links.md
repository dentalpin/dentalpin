# 0044 — Signed patient links to cancel or change an appointment

- **Status:** accepted
- **Date:** 2026-12-18
- **Deciders:** clinic owner, maintainers (#1727)
- **Tags:** online_booking, notifications, security, public routes

## Context

Patients can only cancel or reschedule by phone. `online_booking` already serves one
public, cookie-free, tokenised page (`/p/booking/{clinicId}`) behind the clinic's
perimeter proxy, so a link to it adds no new kind of data processing. Appointment
emails are built in `notifications`, which must not depend on the optional
`online_booking` module.

## Decision

1. **Stateless signed token per appointment** (HS256, `APPOINTMENT_LINK_SECRET_KEY`,
   audience `appointment-manage`, verified with `require_aud=True`): claims are clinic,
   appointment, a *version* (hash of the start time) and `exp` = start of the visit. No
   table. Moving the appointment changes the version; confirming it keeps the link valid,
   while `MANAGEABLE` rejects cancelled, no-show and completed visits.
2. **The token travels only in the URL fragment** and in request bodies, never in a
   path, query or log. Opening a link changes nothing (mail scanners open links);
   cancelling needs an explicit button, once.
3. **Minimum notice is checked on every use** against the clinic's current setting
   (`manage_min_notice_hours`, default 24). Inside that window the page shows the
   clinic phone. The feature is off by default (`manage_links_enabled`), and while off
   the routes answer 404 and the template variables are empty.
4. **Change is a request, not an edit.** `POST .../appointment/change` creates an
   already-confirmed `BookingRequest` for the same patient (the signed link proves
   control of the mailbox) with `replaces_appointment_id`. The old appointment is
   untouched; accepting the request creates the new appointment and cancels the old
   one in the same transaction, under the clinic lock. Either both happen or neither.
5. **Links are built at delivery** by `OnlineBookingModule.get_appointment_links`,
   looked up through the module registry by `notifications` (same pattern as
   `get_booking_branding`), so notifications keeps no dependency on online_booking and
   a retry from the Messages page always carries a link matching the current visit.
6. **Public data is minimal:** the page and its API return only date, time, timezone,
   clinic name and phone. No treatment, professional, cabinet, notes or patient data.

## Consequences

### Good

- No new table, no new processing: same patient, same appointment, same mailbox.
- A stale or forwarded old email cannot act on a moved or cancelled appointment.
- No dependency from `notifications` to `online_booking`.

### Bad / accepted trade-offs

- Anyone holding the email can cancel until the notice window starts (like any
  "manage booking" link). The explicit button, rate limits and the version check bound it.
- The replaced appointment's cancellation email is still sent (and the patient's
  calendar entry removed); the patient therefore gets both a cancellation and a new
  confirmation.
- Booking v1 serves one configured professional: visits with another professional
  can be cancelled online but changed by phone only.

## Alternatives considered

- **`mailto:` buttons** — no code, but reception must act on every reply by hand.
- **Opaque tokens in a table** — allows revocation, but needs a migration, cleanup and
  retention rules for no gain over the version check.
- **Edit the appointment directly on Change** — the patient could free a slot and
  fail to get another; keeping the old visit until acceptance avoids it.
