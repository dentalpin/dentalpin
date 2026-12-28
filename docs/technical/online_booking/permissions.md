---
module: online_booking
last_verified_commit: 06fcc14e
---
# Permissions

`online_booking.settings` controls configuration (including the module-registry setting `logo_includes_name` via `GET/PATCH /api/v1/settings/online_booking`); `online_booking.read` permits listing requests, including the handled history (`GET /requests?status=accepted|rejected|expired`, default `pending`); `online_booking.write` permits decisions. Acceptance additionally requires `agenda.appointments.write` and `patients.write`. Public routes do not use staff sessions and must be exposed separately from the private API.

Only users with `online_booking.settings` can read or change `staff_emails` through the private settings API. Use authorized staff mailboxes only. Receiving an alert grants no access. Opening the link requires sign-in and `online_booking.read` in the relevant clinic. The email editor uses `notifications.templates.read` and `notifications.templates.write`. Staff alerts are separate from patient preferences and manual sends.

`online_booking.settings` also gates the integration entry's credential: `GET /settings/integration` (whether a secret exists and the entry's path), `POST /settings/integration/secret` (generate or replace; the clear secret is returned once) and `DELETE /settings/integration/secret` (close the entry). `POST /integration/{clinic_id}/requests` uses no staff session or permission: it is authenticated by the clinic's HMAC signature (`X-DentalPin-Signature`) and can only create a request for that clinic. Whoever holds the secret can create requests, not read or decide them; treat it like a password and replace it when an integration is retired. Generating, replacing and revoking the secret is not audit-logged: there is no record of who changed it or when.
