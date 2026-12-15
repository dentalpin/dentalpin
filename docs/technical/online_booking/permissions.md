---
module: online_booking
last_verified_commit: 0000000
---
# Permissions

`online_booking.settings` controls configuration; `online_booking.read` permits listing requests, including the handled history (`GET /requests?status=accepted|rejected|expired`, default `pending`); `online_booking.write` permits decisions. Acceptance additionally requires `agenda.appointments.write` and `patients.write`. Public routes do not use staff sessions and must be exposed separately from the private API.

Only users with `online_booking.settings` can read or change `staff_emails` through the private settings API. Use authorized staff mailboxes only. Receiving an alert grants no access. Opening the link requires sign-in and `online_booking.read` in the relevant clinic. The email editor uses `notifications.templates.read` and `notifications.templates.write`. Staff alerts are separate from patient preferences and manual sends.
