---
last_verified_commit: 0000000
---
# Online booking requests

An administrator must enable online booking and configure email and a public confirmation page. Availability follows the working hours of the professional chosen in the settings; appointments of other professionals do not block it. If that professional is deactivated or removed from the clinic, the public page stops offering times and taking requests until an administrator chooses an active professional. Booking can always be switched off; the removed professional is then cleared from the settings. By default patients confirm their request by email. The clinic can skip this step. Reception decides whether to accept or reject each request.

A confirmed request holds its slot until reception decides or its start time. Before acceptance, the system checks appointments again and reports conflicts for reception to resolve. Rejected and expired requests are deleted after 30 days; contact information on accepted requests is erased after 90 days.

The public page ([booking page](screens/booking-page.md)) is part of DentalPin at `/p/booking/<clinic id>`; link to it or embed it in your website with an iframe. It lets visitors choose a visit type and time, provide contact details and complete ALTCHA. When confirmation is enabled, the email link requires selecting “Confirm request”; opening it does not create or confirm an appointment. Patients can also cancel or change an appointment from the buttons in their appointment emails ([manage appointment](screens/manage-appointment.md)); this is off by default.

The calendar highlights dates with availability and lets visitors move between weeks. Phone and email are required. Authorized staff can edit the logo, color, page text, privacy-policy URL and the websites allowed to embed the page in “Public page settings”.

The public page names the clinic in the document title and logo alternative text, and explains when privacy consent is required before submitting.

The booking page may be published on a different hostname from the staff application. Configure the public proxy to serve the page and forward the booking public API routes on that same hostname; contact your administrator for the exact route allowlist. Caddy's single-origin setup and the optional Nuxt API proxy both support this arrangement. The booking hostname does not need to be added to the API's CORS origins.

**Existing split-host deployments:** public booking now requires the page host to forward the public booking API routes, or the frontend to enable `NUXT_API_PROXY=true` with `NUXT_API_BASE_URL_SERVER` pointing to its reachable backend. See the operations guide before upgrading.

### Responsive iframe

Allow the host origin in booking settings. The host can resize the iframe after verifying the message origin and sender:

```html
<iframe id="booking" src="https://booking.example/p/booking/CLINIC_UUID" title="Book an appointment"></iframe>
<script>
const frame = document.querySelector('#booking');
window.addEventListener('message', (event) => {
  if (event.origin !== 'https://booking.example' || event.source !== frame.contentWindow) return;
  if (event.data?.type === 'dentalpin:booking:height' && Number.isFinite(event.data.height))
    frame.style.height = `${event.data.height}px`;
});
</script>
```

The parent must send a referrer that includes its origin; if absent or not allowlisted, no height message is sent. Local HTTP origins are accepted only in development.
