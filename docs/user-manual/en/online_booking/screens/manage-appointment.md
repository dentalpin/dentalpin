---
module: online_booking
screen: manage-appointment
route: /p/booking/manage/[clinicId]
related_endpoints:
  - POST /api/v1/online_booking/public/{clinic_id}/appointment/meta
  - POST /api/v1/online_booking/public/{clinic_id}/appointment/cancel
  - POST /api/v1/online_booking/public/{clinic_id}/appointment/change
related_permissions: []
related_paths:
  - backend/app/modules/online_booking/frontend/pages/p/booking/manage/[clinicId].vue
  - backend/app/modules/online_booking/frontend/composables/usePublicBooking.ts
  - backend/app/modules/agenda/ics.py
  - backend/app/modules/online_booking/manage.py
last_verified_commit: 06fcc14e
---
# Manage your appointment (patient link)

Patients reach this page from the **Cancel** and **Change** buttons in the confirmation and reminder emails, once you turn the option on in [Online requests](requests.md) › Public page settings › **Let patients cancel or change from the appointment emails**. It is off by default; with it off, the emails have no buttons and the page does not exist.

The address is `https://<your-dentalpin-address>/p/booking/manage/<clinic id>#t=<signed token>`. The token belongs to one appointment and stays in the part after `#`, so it never reaches servers or logs.

## What the patient sees

- Only the **date, time, clinic name, address and phone**. Never the treatment, professional, cabinet, notes or any patient data. If you upload a horizontal logo that already contains the name and tick **The logo already includes the clinic name** in settings, only the logo is displayed with the clinic name as its `alt` text; without a logo or if the image fails to load, the clinic name is shown.
- **Add to my calendar** appears when the clinic enables appointment calendars in **Settings › Communications**. Patients can open **Google Calendar** or download `appointment.ics` for Apple Calendar or Outlook. Changing the page language updates the event title. The file identifies the same event as the email attachment so the calendar can recognize a later cancellation. The block stays available inside the minimum notice window and is hidden for invalid links and cancelled or past appointments.
- **Cancel:** opening the link never cancels anything. The patient must press **Yes, cancel my appointment**. The appointment is cancelled, the usual cancellation email is sent (and removes the entry from their calendar if you use calendar attachments) and the appointment history notes "cancelled by the patient from the link".
- **Choose another time:** shows your free times (same rules as the booking page). The patient picks one and presses **Request this time**. The current appointment **stays as it is** until reception accepts the new one.
- If the appointment is closer than the **minimum notice** (24 hours by default) the page shows the clinic phone number instead. The same happens to "Change" when the visit is with a professional other than the one configured for online booking.
- **Reminder emails and defaults:** reminder emails only include the **Cancel** and **Change** buttons when the reminder is sent further in advance than the **minimum notice**. Because both the automatic appointment reminder and the minimum notice default to 24 hours, reminders do not include buttons unless you either send reminders earlier (for example, 48 hours before) or lower the minimum notice.
- A link that is expired, already used, or for an appointment that was moved or cancelled shows one generic "no longer valid" message. Confirming an appointment keeps previously sent links valid.

## What reception sees

The request appears in [Online requests](requests.md) marked **Change of appointment**, with the date of the appointment it replaces and the patient already selected. Pressing **Accept** creates the new appointment and cancels the old one in the same step: either both happen or neither. If reception picks a **different patient** when accepting the request, the new appointment is created for the chosen patient and the original appointment stays as it is (it is not cancelled automatically). The patient receives the confirmation of the new appointment and the cancellation notice of the old one (so their calendar stays correct). If staff notification emails are configured, they are alerted as for any confirmed request.

## Setup

1. Make sure online booking is enabled with a public page URL.
2. In **Online requests › Public page settings** tick **Let patients cancel or change from the appointment emails** and set the **Minimum notice**. Remember that reminders only carry buttons when the reminder lead time is greater than this minimum notice.
3. The server needs the secret `APPOINTMENT_LINK_SECRET_KEY` (at least 32 characters; see the technical overview). Without it no links are generated, and the settings screen displays a warning when the option is enabled.
4. If you publish the booking page through a reverse proxy, allow the new routes listed in the technical overview.
