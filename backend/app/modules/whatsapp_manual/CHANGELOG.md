# Changelog — whatsapp_manual module

## Unreleased

- feat(#1714): Prepare quote and invoice PDFs in the tray and recheck consent before sharing a file or opening a chat with a separate download. Pass the gateway-resolved `public_url` into manual quote drafts (and include it in the default fallback when enabled).

- feat(#1692): offer **Send by WhatsApp** in the mobile agenda quick-actions sheet through the `appointment.mobile.quick_actions` slot (patients with a phone, `whatsapp_manual.write`). It queues a tray draft, so the gateway and the tray check the recorded WhatsApp consent before anything opens in WhatsApp.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- feat(#1587): Walk through pending drafts with a staff confirmation after each return.
- fix(#1211): the draft's `appointment_date` uses the message locale's date order instead of a fixed `dd/mm/yyyy`.
- Use the shared template renderer and support restoring existing system text from Notifications settings (#950).

- Add a clinic-selected WhatsApp adapter, pending tray and staff-declared sends (#875).
- Add point-send actions on the patient and appointment views.
- Expire appointment drafts and preserve the staff declaration in communication history.
