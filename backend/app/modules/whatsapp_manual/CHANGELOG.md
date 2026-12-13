# Changelog — whatsapp_manual module

## Unreleased

- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- feat(#1587): Walk through pending drafts with a staff confirmation after each return.
- fix(#1211): the draft's `appointment_date` uses the message locale's date order instead of a fixed `dd/mm/yyyy`.
- Use the shared template renderer and support restoring existing system text from Notifications settings (#950).

- Add a clinic-selected WhatsApp adapter, pending tray and staff-declared sends (#875).
- Add point-send actions on the patient and appointment views.
- Expire appointment drafts and preserve the staff declaration in communication history.
