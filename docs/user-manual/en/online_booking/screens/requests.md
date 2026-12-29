---
module: online_booking
screen: requests
route: /online-booking
related_endpoints:
  - GET /api/v1/online_booking/requests
  - GET /api/v1/online_booking/requests/count
  - GET /api/v1/online_booking/requests/{request_id}/patient-suggestions
  - GET /api/v1/online_booking/requests/{request_id}/free-slots
  - POST /api/v1/online_booking/requests/{request_id}/accept
  - POST /api/v1/online_booking/requests/{request_id}/reject
  - GET /api/v1/settings/{module}
  - PATCH /api/v1/settings/{module}
  - GET /api/v1/online_booking/settings/integration
  - POST /api/v1/online_booking/settings/integration/secret
  - DELETE /api/v1/online_booking/settings/integration/secret
  - GET /api/v1/patients
related_permissions:
  - online_booking.read
  - online_booking.write
  - online_booking.settings
  - agenda.appointments.write
  - patients.read
  - patients.write
  - agenda.appointments.read
  - agenda.cabinets.read
related_paths:
  - backend/app/modules/online_booking/frontend/pages/online-booking/index.vue
last_verified_commit: e49386379
---
# Online requests

The menu shows the number of confirmed requests awaiting a decision. Review the date, reason and status. Select **Accept** on a confirmed request to open the form. To create an appointment, check the professional (preselected from the request when still available), an optional cabinet and duration (initially the configured duration for the reason). Select a suggested patient matching the phone or email, search for one, or create one after reviewing the editable prefilled contact details (a single full name is split at its last space: everything before it is the first name). Select **Create appointment**.

The **Date** and **Time** fields in the accept form start at the requested slot, on the clinic's clock. If you agreed another time with the patient, change them: the appointment is created at that time (it must be in the future), the patient's appointment email shows it, and the form shows **Requested: ...** with the original. The original slot is released. If a confirmed request's requested slot has already passed, it stays in **Pending** for 7 days with a **Requested time has passed** badge; you can still reject it or accept it by entering a new future date and time (the date and time fields start empty and are required). If the new time is occupied for the professional or cabinet you chose, the form reports it and nothing is created.

Patient suggestions show whether the match is by email, phone or name. A name match is weaker, so verify the patient before selecting. The search box starts with the requester’s name.

To reject it, provide a message sent by email. If the slot is occupied, refresh the list; if the request is still pending, reject it and ask the patient to submit a new request for another time.

When you create a new patient, the first name and last name are both required, as on the patient record. A request name that is not exactly two words stays whole in the first name, with the last name empty for you to complete.

Creating and confirming a request checks the configured professional's appointments and holds; accepting checks the professional and cabinet you choose. Agenda permits overlapping appointments; if a later appointment occupies the slot, the next booking decision rejects the conflict.

Administrators can open **Public page settings** to enable booking and configure the responsible professional, URL, start interval, booking window, minimum notice and ordered visit reasons with Spanish and English names, duration and active status. Deactivate old reasons to preserve existing requests. Upload a static PNG, JPG or WebP logo of up to 512 KB and 1024 × 1024 pixels. Metadata is removed when saving. Under the logo you can tick **The logo already includes the clinic name** (off by default and disabled without a logo) so the appointment management page shows only the logo without repeating the name beside it; the setting is saved with **Save**. Enter the privacy-policy URL (https) and, if you embed the page in your website, the websites allowed to embed it; the page address is shown under those fields (details in [Public booking page](booking-page.md)). Save before selecting **View public page**. Manage holidays and closures under Clinic hours, Special dates.

In Settings, configure rules, per-reason buffers and daily, weekly and contact limits. Empty limits are unlimited. Limits and buffers apply only to the responsible professional's own requests and appointments. An accepted booking counts on the day of its appointment; if you move the visit it counts on the new day, and if you cancel it or mark it as a no-show it frees the place. Choose whether to ask about existing patients and allow a comment; the form asks patients not to include medical information. The optional redirect URL must use HTTPS.

When saving settings, validation errors identify the affected field. Each visit reason duration is limited to 480 minutes.

Creating a patient while accepting a request does not send the generic patient welcome message.

## History of handled requests

Above the list, the tabs **Pending**, **Accepted**, **Rejected** and **Expired** filter the requests. **Pending** is the list described above. The other tabs are read-only and show the newest decision first, with the slot, the decision date, who decided it and, for rejected requests, the message sent. An accepted request links to its appointment in the agenda (the link is missing if the appointment was later deleted). **Expired** lists requests the patient never confirmed in time, and confirmed requests nobody decided within 7 days after the requested visit time; they have no decision maker. The history follows data retention: rejected and expired requests are removed 30 days after the decision, and accepted requests lose the contact name, email, phone and comment after 90 days, shown as "Contact data removed".

## Email staff about confirmed requests

In **Public page settings**, find **Notify new requests to**. Select **Add email** for each authorized staff address (up to ten) and save. Duplicate addresses count once. To turn alerts off, remove every address with the trash icon and save.

Staff alerts go out when the patient confirms by email or immediately if email confirmation is off. Each recipient gets a separate email with the date, time, reason, professional and an inbox link. Open the link and sign in to the clinic to accept or reject the request. The email omits the patient's name, contact details and comment. Edit **Confirmed online request (staff)** in the Notifications email templates.

## Email confirmation

In **Public page settings**, **Require email confirmation** is on by default. Links last 10 minutes. Choose a window from 10 to 1440 minutes (24 hours) and save. Changes apply to new requests.

Clear the checkbox and save to receive new requests as **Confirmed** immediately. They hold the slot until a decision or the requested start time. After that time, you have seven days to reject the request or accept it for a future slot. The email address is unverified, so check the contact details before creating the appointment. In **Notifications → Templates**, select email and **Online request received** to edit the receipt in English or Spanish. If the system skips the summary email, the request still reaches the inbox and staff alerts are still attempted.

## Requests taken by phone or chat

If the clinic uses a phone assistant, a chat or a call centre connected to DentalPin, the requests it takes arrive in this same list with a **Phone**, **Chat** or **Other channel** label next to the status. The person already chose the time with the assistant, so the request arrives confirmed and holds the slot. Accept or reject it as usual.

These requests often have no email. Find the patient by the phone number or create one. If you reject a request without email, the message is saved but not sent: call the person to tell them.

To connect an integration, an administrator opens **Public page settings**, saves the settings if they were never saved, and under **Requests from integrations** selects **Generate secret**. Copy the secret then: it is shown only once. Give the integration provider the secret and the **Address for the integration** through a secure channel, never by ordinary email or chat. The integration follows the same rules as the public page: booking enabled, visit reasons, limits and free times.

**Replace secret** creates a new one and the old one stops working at once; use it if the secret may have leaked or when you change provider. **Close access** stops the integration from sending requests; those already received stay in the list. DentalPin keeps no record of who changes the secret or when: note it elsewhere if you need it.

These requests do not go through the public page or its privacy link. Agree with the integration provider that it tells the person, during the call or chat, who is collecting their data and why.

The form also shows a month calendar with the free times of the chosen professional: days with free times are green, closed days are dimmed. Pick a day and a time to fill the date and time fields (they stay editable).


In online booking settings, **Latest start time for online booking** lets you set an optional limit for each weekday. Online slots starting at the limit remain available, including long appointments. The clinic can still schedule appointments later. Choose **No limit** to remove a limit, then save.
