# Changelog

All notable changes to DentalPin are documented here. Format loosely
follows [Keep a Changelog](https://keepachangelog.com/) and the project
uses [Semantic Versioning](https://semver.org/).

The `v2.0` line is the first to ship with the post-Fase-B module
architecture: the monolithic `clinical` module is gone, replaced by
four purpose-built modules, and every official module now ships its
frontend as a Nuxt layer under its own Python package.

## [Unreleased]

## [2.15.0] - 2027-01-02

**Update as soon as you can:** this version closes security problems, some of
them between clinics that share a server.

New: a Pending card on the home screen, record search, quote and invoice
PDFs by email or WhatsApp, a Family window for guardians and siblings, an
optional single odontogram, production by professional, patient intake on a
clinic tablet, and more control over online booking and reminders. Thanks
@ricksesp, @ZoliQua, @loka0001, @hirad121, @dentistfrankchen and @enezmeric.

### Upgrade notes

- **Database:** module migrations in documents (`doc_0005`), notifications
  (`notif_0010`), online_booking (`ob_0010`), patient_intake (`pint_0003`)
  and patients (`pat_0005`). Run `python -m app.cli db upgrade` as usual.
- **Search:** `pat_0005` enables the PostgreSQL `unaccent` extension when the
  database user may do it. Without that right it uses a built-in table, so
  there is nothing to prepare.
- **Staff in several clinics:** only an administrator of all their clinics can
  change the account or create an access link for it.
- **Roles:** changing the professional of a performed treatment and the
  production report are for administrators only by default.
- **Emails:** quote and invoice emails now carry the PDF attached.
- **Managing users:** a custom role that manages users can no longer give the
  administrator role, or change the email, role or access link of an
  administrator. Only an administrator can.
- **Several clinics on one server:** if you imported data from another program,
  check each clinic's list in Settings → Users and remove anyone who does not
  work there. Memberships added by earlier imports are not undone, and access
  links already sent stay valid for up to seven days.
- **Invoice numbers:** the number and fiscal year now follow the issue date.
  A date in a future year is refused, and so is one in an earlier year once the
  yearly series has started the new one.
- **Stock:** treatments priced per tooth now deduct the linked quantity for each
  tooth. If you had raised a quantity by hand to make up for it, lower it again.
- **Cabinet hours:** the report counts completed appointments only, so the
  figures can be lower than before.
- **API:** `PATCH /treatment-plans/{id}/status` only completes or archives a
  plan; use the confirm, reopen, close and reactivate endpoints for the rest.
  Schedule availability and analytics accept at most 366 days per request.
- **Sistema TS (Italy):** the Agenzia delle Entrate certificate shipped with the
  module expires on 23 January 2027. Until a version ships the new one, upload
  it in the Sistema TS settings.
- **Italian e-invoicing (SdI) by PEC:** the mail server must have a valid
  certificate for the configured IMAP host. Check it with the connection test in
  the module settings after updating.

### Security

- **Users:** for someone who works in several clinics, only an administrator of all of them can change their account (name, email, licence number, active) or create an access link. Role and "attends patients" stay per clinic (#1988, thanks @ZoliQua).
- **Migration import:** a staff email that is already registered in another clinic is imported as a separate account with a placeholder email and a warning (#1988, thanks @ZoliQua).
- **Agenda and payments:** a booking or payment is accepted only for a patient and professional of the same clinic, in the screens, the API and the assistant (#1989, thanks @ZoliQua).
- **Users:** the administrator role, and the email, role and access link of an administrator, are managed by an administrator (#2044, thanks @ZoliQua).
- **Quotes:** the online quote page receives only the quote fields it displays (#2050, thanks @ZoliQua).
- **Treatment plans:** the status endpoint completes a plan with nothing left to do or archives a completed one; the other steps use their own endpoints and permissions (#2039, thanks @ZoliQua).
- **Assistant:** it runs only the tools offered in that turn, and a failed call names the field and the reason (#2041, thanks @ZoliQua).
- **Assistant:** creating a lead and converting one to a patient are offered to the same roles as the Leads page (#2049, thanks @ZoliQua).
- **Messages:** a message about an appointment or quote is sent only to the patient it belongs to (#2045, thanks @ZoliQua).
- **Browser notifications:** a browser is registered only with the address of a public push service, like the webhooks (#2051, thanks @ZoliQua).
- **Login:** a failed sign-in always does the same password check (#2046, thanks @ZoliQua).
- **Schedules:** availability and analytics requests cover at most 366 days (#2043, thanks @ZoliQua).
- **Documents and photos:** images over 80 megapixels that cannot be read at a smaller size are stored without a preview; the original opens instead (#2047, thanks @ZoliQua).
- **Patients:** the return link of the patient page only leads to a page of the app (#2055).
- **Italian e-invoicing (SdI):** reading the PEC mailbox checks the mail server's certificate, as sending already did (#2055).
- **Assistant:** the log of tool calls shows each user their own; only administrators see everyone's (#2055).
- **Assistant:** answers no longer show images or other content from external addresses (#2055).
- **Agenda:** treatments of a plan can only be linked to an appointment of that patient (#2055).

### Added

- **Home:** a **Pending** card counts what is waiting: calls to make, quotes without an answer, plans without an appointment, online booking requests, failed messages and open tasks. Each counter opens its list, and each module adds its own with `registerPendingCounter` (#1956, thanks @ricksesp).
- **Online booking:** patients can add an appointment to Google Calendar or download the same calendar event as the email attachment from the manage page when the clinic enables appointment calendars (#1949).
- **Online booking:** option **"The logo already includes the clinic name"** (`logo_includes_name`, off by default, declared through the ADR 0042 module settings registry without a migration) under the logo in Public page settings. When enabled with an uploaded logo, the patient appointment management page (`/p/booking/manage/{clinicId}`) shows only the logo with the clinic name as its `alt` text, and falls back to displaying the clinic name if the image fails to load (#1959).
- **Patients clinical:** legal guardian lookup in the patient edit modal searches existing non-archived patients and previously entered guardians by name, ID number or phone (with masked IDs in the list, full details fetched and audited on selection, and overwrite confirmation when fields are already filled) (#1977, thanks @ricksesp).
- **Persian (`fa`) interface, stage 2 of 3 (#1329):** every module screen, including the public online booking pages, at exact key parity with English. The country e-invoicing modules (Verifactu, SdI, Sistema TS, NAV Online) stay as they are, like in Hindi. The core strings that newer features had left in English in `fa.json` are translated too (#1961, thanks @hirad121).
- **Agenda:** the Visit days calendar shows colored appointment bars and visit dots, with daily counts by professional and improved contrast on blue chips (#1834).
- **Users:** the professional's licence (colegiado) number can be set, changed and cleared in Settings → Users (when creating a user and in Edit user, for users who practise as professionals). It was already printed on informed consents but had no way to be entered (#1858, thanks @ricksesp).
- **Documents:** the public consent signing page shows the patient's identity document and date of birth in the header and prefills the signer ID field when the patient signs (cleared for a guardian or representative) (#1871, #1874, #1916).
- Global record search (#1875): one box on the home screen, plus a header button and the `/` shortcut, finds patients, appointments, quotes, invoices and payments. Each module contributes through `BaseModule.get_search_providers()`, gated by the permission of its own list; no clinical content; the typed text travels in the request body, not the URL. See `docs/technical/global-search.md`.
- **Quotes and invoices:** preview the PDF, and send it attached by email or by hand through WhatsApp. A clinic setting removes the online quote link from messages (#1716, thanks @ricksesp).
- **Odontogram:** single odontogram, off by default (Settings → Clinical): one chart to note what the patient needs, record what was already there, prepare the quote and mark treatments as performed (#1778, #1839, thanks @ricksesp).
- **Patients:** the **Family** window applies one legal guardian and the sibling and parent links to several patients at once (#1981, thanks @ricksesp).
- **Patient intake:** staff can give the patient a 30-minute link or QR on a clinic tablet to fill in personal data and a health questionnaire, which reception and the dentist review (#1879, thanks @ricksesp).
- **Reports:** production by professional, with detail, subtotals, CSV and print. Administrators only by default (#1837, thanks @ricksesp).
- **Reports:** correct the professional of several performed treatments and sessions at once; on a single treatment it can be changed from the odontogram. Administrators only by default (#1847, #1984, thanks @ricksesp).
- **Agenda:** go to a date from the header, with a month calendar and shortcuts for 2 weeks and 1, 3 or 6 months (#1991, thanks @ricksesp).
- **Agenda:** booking a treatment with several sessions shows the next instalment and its amount (#1890, thanks @ricksesp).
- **Treatment plans:** agree a price per instalment when adding a recurring treatment (#1888, thanks @ricksesp).
- **Treatment plans:** deleting a plan asks whether to keep or remove the production of its completed sessions (#1970, thanks @ricksesp).
- **Notifications:** appointment reminders can go out a number of open days before the visit, at a chosen time (#1590, thanks @ricksesp).
- **Notifications:** optional setting to send appointment notices (confirmation, reminder, cancellation) without a signed communication consent. Off by default; opt-outs and "do not contact" still apply (#1753, thanks @ricksesp).
- **Notifications:** the online booking confirmation and rejection emails can be edited in the templates (#1749, thanks @ricksesp).
- **Messages:** a tab in the patient record with their messages and consent status, and an overview of what each role can do (#1845, thanks @ricksesp).
- **Recall reminders:** send the review reminder 1 to 60 days before it is due (#1962, thanks @ricksesp).
- **Online booking:** the email confirmation step is optional and its time limit configurable (#1594, thanks @ricksesp).
- **Online booking:** latest start time for online slots, per weekday (#1971, thanks @ricksesp).
- **Online booking:** reception sees a calendar of free times when accepting a request (#1884, thanks @ricksesp).
- **Documents:** consents record the practitioner, warn about missing data before signing and have a clearer PDF (#1853, thanks @ricksesp).
- **Billing:** sort a patient's invoices by any column (#1886, thanks @ricksesp).
- **Treatment plans:** pending, active and closed plans can be deleted too, also from the plan's own menu. A completed plan, one with an accepted quote or one linked to an appointment is kept, and the screen says why (#2035, thanks @ricksesp).
- **Billing:** **Use guardian details** copies the legal guardian into a patient's billing details, to review before saving. Issued invoices do not change (#2042, thanks @ricksesp).
- **Billing:** **View PDF** on every row of the invoice list (#2011, thanks @ricksesp).

### Changed

- **Payments:** the patient's name in the payments list links to the patient record, opened on Administration > Payments, in the table and the mobile cards. Without permission to read patients it stays plain text (#1867, thanks @ricksesp).
- **Building from source:** the frontend production build peaks at about 5.3 GB of memory instead of 6.8 GB (#322).
- **Patients:** a first or last name typed entirely in capitals is stored as a normal name (`GARCÍA LÓPEZ` → `García López`), from any form or import. Retype it in capitals when editing to keep it that way (#2000, thanks @ricksesp).
- **Patients:** the legal guardian window starts with a search or a new entry, shows errors next to each field and asks before removing the guardian. A new guardian starts blank (#2037, thanks @ricksesp).

### Fixed

- **Treatment consumables:** performing three crowns priced per tooth now deducts three times the linked quantity. Other pricing strategies still deduct once per treatment (#2007, thanks @dentistfrankchen).
- **Migration import:** importing several years of recalls now keeps the latest open follow-up available for appointment linking. Older entries stay in the patient's history as cancelled (#2008, thanks @dentistfrankchen).
- **Sistema TS:** pressing **Send now** while the automatic run is sending no longer sends the same invoice twice, which could leave an accepted invoice shown as rejected (#1972).
- **Recalls:** the summary cards open the list they count, a switch shows completed recalls, and the screen is now called "Patients to contact" (#1980, thanks @ricksesp).
- **Treatment consumables:** performing a treatment no longer deducts an inventory item that was deactivated, and the consumables list marks such items as inactive (#1930).
- **Catalog:** treatments of a deleted category are listed in Settings → Catalog under "Treatments in deleted categories", so they can be edited, moved or deactivated; they had disappeared from the page while still being offered when quoting and planning (#1932).
- **Procurement:** a deleted supplier or deactivated item no longer shows in the supplier-items list, and new links or purchase orders to them are refused (#1934).
- **Reports:** clicking a tile, a day of the collections chart or a payment method on the reports dashboard opens the detail on the period, day or method you clicked instead of the current month (#1936).
- **Catalog:** in a language the default treatments have no name in (German, Hungarian, Italian, Polish, Portuguese and others), the treatment edit window shows the Spanish or English name and saves; before, the name was empty and Save did nothing (#1938).
- **Catalog:** editing a VAT type's name in one language no longer deletes its name in the other languages (#1940).
- **Patients:** saving the personal-data window no longer erases the ID document, birth date or phone a consent had just saved to the patient; it sends only the fields you changed (#1942).
- **Reports:** the Budgets report "By professional" card counts each quote for its assigned professional instead of whoever created it, and quotes with no professional show under "Unassigned" (#1944).
- **Messages:** clicking **Failed (last 30 days)** or **Skipped by consent (30 days)** lists the messages the counter counted, not every matching message ever; a date range filter now covers whole clinic days, so **To date** set to today includes today's messages (#1946).
- **Treatment plans:** changing the surfaces of a planned treatment in the odontogram now updates the plan and the draft quote to the new surfaces and price, and is refused once the quote has been sent (#1951).
- **Activity journal:** booking a visit, creating or archiving a patient, sending a quote or invoice, rejecting a quote, adding or removing plan items, syncing a plan to its quote and creating a recall now record the staff member who did it (#1953).
- **Recalls:** nobody who still has to be called drops out of the call list: overdue months, unanswered calls and old bookings without an appointment stay in it (#1957, thanks @ricksesp).
- **Recall reminders:** recent edits reopen the catch-up window and scheduled reminders render an absent reason as empty.
- **Migration import:** importing a second file in the same worker could duplicate treatments, skip refunds or carry quote numbers over from another clinic (#1785).
- **Quotes:** the quotes list no longer marks a quote as expired on its last valid day, and the *Expiring soon* filter uses the clinic's date, not the browser's (#1897).
- **Razorpay:** dentists, assistants and receptionists can use the UPI QR, Checkout and payment-link options in "Record payment"; they were disabled with an "Access denied" message for everyone but admins (#1909).
- **Migration import:** resuming an import, or importing a newer file, no longer skips the remaining invoices or books a family payment to one patient, and an import interrupted by a restart can be run again (#1784).
- **Home:** the today tiles and timeline show the clinic's day when the device is set to another time zone (#1893).
- **Lists:** the date filter presets (Today, 7 days, 30 days, This month, Quarter, Year) count from the clinic's date, not the device's, so a computer in another time zone no longer asks for the clinic's tomorrow (#1895).
- **Agenda:** when the browser is in a different time zone from the clinic, the agenda opens on the clinic's today and shows every appointment of the day, instead of missing the evening or morning ones (#1899).
- **Media:** the photo viewer no longer offers *Pair* / *Unpair* for before/after photos to roles that can only view photos; they got "Access denied". *Compare* stays available (#1901).
- **Sistema TS:** paid invoices accepted by the test service are now filed after the switch to production, and a submission interrupted by a restart is sent again instead of staying in "sending" (#1792).
- **Billing:** a draft invoice can no longer be edited, deleted or voided by a request that runs while it is being issued, and issuing uses the lines and totals saved last (#1793).
- **Sistema TS:** a document still in the queue when a patient records the opposition is sent without the codice fiscale, and one already filed with it by mistake is corrected (#1791).
- **Appointments:** cancelling a past appointment no longer sends the patient a cancellation notice, and the assistant offers to fill a freed slot only when it is later today (#1311).
- **Users:** trim surrounding whitespace on `professional_id` before enforcing the 50-character limit on create and update, and remove the Spanish "(colegiado)" suffix from non-Spanish `settings.professionalId` labels (#1917).
- **Payments:** "Collect" on a quote prefills the pending amount rounded to cents, and typing it reads as fully settled instead of "pending after 0,00 €" (#1905).
- **Notifications:** automatic appointment reminders also go out for a clinic that never opened the notification settings; before, it got confirmations but no reminders (#1911).
- **Notifications:** the reminder timing in Settings → Notifications ("Send 24 hours before", "1 open day before at 10:00", the fallback hours) is translated again in Arabic, Chinese, French, German, Hindi, Hungarian, Italian, Polish, Portuguese, Tamil and Telugu; it was shown in English (#1913).
- **Verifactu:** on a rejected invoice, staff no longer get a "Fix my fiscal data" button that opens a locked settings page, and hygienists no longer get an "Edit customer data" button they cannot save; the alert says to ask an administrator (#1903).
- **Billing:** the Invoice from quote page shows the totals of the invoice it creates; with several lines carrying half a cent of VAT, its total was a few cents off (#1907).
- **Search:** free-text searches ignore case and accents: `rodriguez` finds `Rodríguez` (#1878, #1929, thanks @ricksesp).
- **Billing:** credit notes are deducted from the pending balance, the overdue lists and the payment limits (#1848, thanks @ricksesp).
- **Billing:** a new invoice opened from a patient has that patient selected (#1877, thanks @enezmeric).
- **Payments:** the refunds report opens again (#1775, thanks @ricksesp).
- **Payments:** the credit shown in the patients list is the same as in the patient's record (#1873, thanks @ricksesp).
- **Patients:** gender, document, profession, notes and address are shown in the record even when empty (#1868, thanks @ricksesp).
- **Patients:** the budgets card no longer links to the list of the whole clinic (#1882, thanks @ricksesp).
- **Treatment plans:** a treatment deleted from the odontogram is no longer offered when booking (#1892, thanks @ricksesp).
- **Schedules:** past special dates are hidden by default (#1975, thanks @ricksesp).
- **Verifactu:** the invoice list shows a single severity chip next to the problems-only filter (#1992, thanks @loka0001).
- **Quotes:** a sent quote follows the clinic's verification setting for its public link (#1862, thanks @loka0001).
- **Email:** a message the server accepted stays as sent when the connection fails while closing (#1860, thanks @loka0001).
- **Notifications:** a message for a channel that is not set up stops retrying after the usual attempts (#1861, thanks @loka0001).
- **Migration import:** a file shared by several patients is attached to all of them (#1863, thanks @loka0001).
- **Assistant:** a confirmed action that fails halfway no longer leaves part of its changes saved (#1864, thanks @loka0001).
- **Billing:** the invoice number and fiscal year come from the issue date, and an issue date in a closed or future fiscal year is refused (#2015, thanks @loka0001).
- **Billing:** refunded payments are marked on the invoice and in the patient's billing summary, with the amount that is left (#2005, thanks @ricksesp).
- **Quotes and invoices:** half a cent always rounds up, so an invoice no longer differs by a cent from its quote (#2019, thanks @loka0001).
- **Odontogram:** a treatment that belongs to a plan, a quote, an invoice or a completed session can no longer be deleted from the chart; the message says what it is linked to (#2009, thanks @loka0001).
- **Odontogram:** a lower bridge that crosses the midline proposes its two ends as pillars, and the tooth card no longer covers the confirmation window (#1999, thanks @ricksesp).
- **Razorpay:** cancelling a payment request also closes its link or QR at Razorpay, and money that arrives afterwards is flagged in the webhook status of the Razorpay settings (#2018, thanks @loka0001).
- **Data erasure:** erasing a patient also removes their details from the assistant's logs (#2016, thanks @loka0001).
- **Reports:** cabinet hours no longer count cancelled appointments and no-shows (#2020, thanks @loka0001).
- **Patient segments:** archived patients are not counted or listed, and cannot be added to a segment (#2021, thanks @loka0001).
- **Home:** Recent patients shows each patient's last visit instead of the day the record was created (#2002, thanks @ricksesp).
- **Payments:** the patient's payments show the payment method in the language of the screen (#2025, thanks @ricksesp).
- **Agenda:** the border of the professional filter chips is no longer cut off (#2052, thanks @ricksesp).

## [2.14.0] - 2026-12-23

New: patients can cancel or change an appointment from the email, a page
with every message sent, recurring treatments with instalments, recording a
treatment without a plan, WhatsApp through your own Evolution API server,
and a faster agenda on desktop and mobile. It also includes the 2.13.1
security fix and a long list of corrections. Thanks @ricksesp, @ZoliQua,
@BuiltByJL, @convernia, @vitorvbarcelos, @Ashwandhika-R and
@eastagile-tracker.

### Upgrade notes

- **Database:** a core migration (`0013`) and module migrations in agenda
  (`ag_0007`), catalog (`cat_0006`), imaging_viewer (`iv_0002`), leads
  (`leads_0003`), odontogram (`odo_0003`), online_booking (`ob_0006` to
  `ob_0009`), patients (`pat_0004`) and recalls (`rec_0002`). Run
  `python -m app.cli db upgrade` as usual.
- **Appointment links:** to offer cancel and change buttons in emails, set
  `APPOINTMENT_LINK_SECRET_KEY` (`openssl rand -hex 32`, minimum 32
  characters) and enable them in the online booking settings. Without it,
  emails go out without the buttons.
- **Reminders:** confirmed appointments now get the automatic reminder too.
- **Roles:** receptionists no longer see allergy and interaction warnings.
- **API clients:** issuing an invoice applies on-account money only when the
  request sends `apply_on_account: true`.
- **Error tracking:** if you use `SENTRY_DSN`, review and delete the events
  stored before this version.
- **Building from source:** the frontend production build now peaks at
  about 7 GB of memory. The published images need no build.

### Security

- **Patients:** the allergy and interaction warnings in the patient header and on Prescriptions are shown only to roles that can read the medical history. Receptionists no longer get them.
- **Error tracking:** with `SENTRY_DSN` set, reports no longer include request bodies, local variables or structured log data. If you had it on, review and delete the stored events.

### Added

- **Treatment plans:** convert diagnosed conditions directly into draft plan treatments inheriting tooth and surfaces — via an optional "Include from diagnosis" checklist when creating a plan (omitted when the patient has no uncovered diagnoses) and an "Unplanned diagnoses" strip inside unlocked draft plans ([#1777](https://github.com/dentalpin/dentalpin/issues/1777)).
- **Agenda:** mark specialist visit days directly from the calendar toolbar using a multi-select monthly calendar, with high-contrast colored badges in the weekly, daily, and mobile views (informative only; does not block or open booking slots).
- **Online booking:** a phone assistant, chat or call centre can send requests with a chosen slot straight to the inbox, signed with a per-clinic secret (Online requests → Public page settings); each request shows where it came from (#1548).
- **Leads:** the same senders can leave an enquiry with no slot (a call-back request) through the leads intake key: the email is optional, the lead card and the recall note show where it came from, and a repeated delivery of the same enquiry creates no second lead (#1548).
- **`whatsapp_evolution`** — new community module: WhatsApp from the clinic's own number through a self-hosted Evolution API server (QR pairing, sending, patient replies and delivery receipts in the conversation). Notification channel adapters may now declare `session_window_free` to allow free-form replies outside the 24h window.
- **Agenda:** clinics can include a calendar attachment and Google Calendar link in patient appointment emails ([#1724](https://github.com/dentalpin/dentalpin/issues/1724)).
- **Online booking:** patients can cancel or change an appointment from buttons in the confirmation and reminder emails, through a signed link that expires when the appointment starts. Off until `APPOINTMENT_LINK_SECRET_KEY` is set and the clinic enables it (#1752, thanks @ricksesp).
- **Messages:** a new page lists every outbound message of every channel, with filters, the reason a send failed, **Retry** and **Cancel** (#1800, thanks @ricksesp).
- **Patient timeline:** a communication entry opens to show the message, its recipient and its delivery status (#1613, thanks @ricksesp).
- **Home:** bulk reminders and confirmations for the next day the clinic opens (#1592, thanks @ricksesp).
- **Notifications:** optional clinic logo and accent colour in the emails sent to patients (#1598, thanks @ricksesp).
- **Online booking:** staff email alert when a visitor confirms a request, another date and time can be chosen when accepting it, a history of accepted, rejected and expired requests, and a 7-day grace period to accept a request whose slot has passed (#1591, #1619, #1620, #1636, thanks @ricksesp).
- **Agenda:** 15-minute scale, current-time line, zoom, collapsed overlaps and day jump on desktop, plus a preview card when hovering an appointment (#1661, #1691, thanks @ricksesp).
- **Agenda, mobile:** slot finder, compact professional and cabinet picker, and quick actions on each appointment (call, status, move, cancel) (#1696, thanks @ricksesp).
- **Agenda:** the week view shows each professional's working hours (#1586, thanks @ricksesp).
- **Odontogram:** record a treatment as performed without a treatment plan, choosing who performed it and confirming the amount (#1610, #1616, #1634, #1813, thanks @ricksesp).
- **Odontogram:** whole-mouth and whole-arch treatments open a detail popover and can be deleted from it (#1635, thanks @ricksesp).
- **Treatment plans:** recurring treatments with a number of instalments, for catalog items that allow them (#1700, thanks @ricksesp).
- **Treatment plans:** add treatments already planned in the odontogram to a plan (#1659, thanks @ricksesp).
- **Billing:** apply money the patient has on account to a manual invoice; issuing one asks first when there is balance available (#1660, #1805, thanks @ricksesp).
- **Patients:** secondary phone numbers on the contact card, and the home address can be edited from the demographics window; the data import keeps secondary phones, city, province and country (#1497, #1694, thanks @ricksesp).
- **Documents:** staff can delete consent drafts that were never signed, and consent templates accept `{{ patient_phone }}` (#1496, #1596, thanks @ricksesp).
- **Browser tabs:** each section, patient and numbered record has its own tab title; patients show as first name and initial (#1689, thanks @ricksesp).

### Changed

- **Notifications:** automatic appointment reminders also go to confirmed appointments; only unconfirmed ones got them before (#1803, thanks @BuiltByJL).
- **Budget:** automatic quote reminders go out at 09:00 in the clinic's time zone instead of 09:00 UTC (#1498, thanks @BuiltByJL).
- **Budget / Billing:** cleaner quote PDF, and the document letterhead is now used on quotes and invoices (#1705, thanks @ricksesp).
- **Patients:** the last visit also counts performed treatments, not only completed appointments (#1578, thanks @ricksesp).
- **Billing:** an invoice can be issued for a patient without a tax ID when the country rules allow it (#1628, thanks @ricksesp).
- **Brazilian Portuguese:** European Portuguese wording is replaced in more than 300 texts (#1701, thanks @vitorvbarcelos).

### Fixed

- **Treatment plans:** cancelling every session cancels the item, removes its unused planned odontogram treatment, and creates no earned payment. Active plans complete when all items are completed or cancelled; non-active plans reject last-session cancellation. Cancelled items remain visible, do not inflate plan totals, and leave accepted quotes unchanged (#1118, #1199, thanks @Ashwandhika-R).
- **Patients:** the list filtered by debt loads when hundreds of patients match (#1477, thanks @ricksesp).
- **Patient intake:** sending a first-visit form no longer stops the patient's reminders; communication choices apply once reception reviews them (#1524, thanks @ricksesp).
- **Online booking:** accepting a request suggests existing patients whose phone was saved in another format, and the public page no longer depends on the staff API (#1584, #1604, thanks @ricksesp).
- **Notifications:** restoring a manual WhatsApp template brings back its localized text, optional variables print empty instead of failing, clinic addresses are formatted in every channel, and the preview scrolls (#1600, #1601, #1602, #1608, thanks @ricksesp).
- **Agenda:** the day view hides the columns of deselected professionals, and the mobile header no longer squeezes into one row (#1687, #1695, thanks @ricksesp).
- **Odontogram:** mesial and distal surfaces are no longer swapped in the occlusal view; stored data was already right (#1718, thanks @ricksesp).
- **Documents:** the letterhead settings are saved; they were empty after reloading. Editing a consent template scrolls to the editor (#1704, #1709, thanks @ricksesp).
- **Billing:** the invoice billing address falls back to the patient's address (#1623, thanks @ricksesp).
- **Billing:** issuing an invoice from a quote that already has a payment no longer ends in a server error (#1838, thanks @ricksesp).
- **Orthodontics:** the summary card shows only that patient's case (#1618, thanks @ricksesp).
- **Patients / Catalog:** the document type selector uses the full width of its field, and the odontogram display options are translated (#1605, #1625, thanks @ricksesp).
- **Selects:** dropdowns grow to fit their options within the available space and truncate longer labels when needed. (#1796)
- **Notifications:** appointment emails are sent even if calendar generation fails (#1797).
- **Inventory:** a note typed in the stock adjustment field is saved only with that adjustment; it used to be added to every later +/- click on any item (#1808).
- **Billing:** opening an invoice right after another one no longer shows the previous invoice (its number, patient, lines and buttons) while the new one loads, or under the new address when it fails to load; with Verifactu, a draft no longer shows the previous invoice's rejected banner and its retry button (#1810).
- **India GST:** the GST report and its CSV export leave out invoices brought in by the data import; they were listed with zero taxable value and zero tax and counted in the invoice total (#1812).
- **Accounting export:** in the Excel (`;`) file a fractional VAT rate is written with a decimal comma (`5,5`) like the amounts; it used to be `5.5`, which Spanish Excel reads as a date (#1820).
- **GDPR:** the patient access log CSV gives each access time in the clinic's timezone with its UTC offset, as the screen shows it; it printed UTC, so an access just after midnight appeared on the previous day, outside the requested dates (#1822).
- **GDPR / Payment gateways:** erasing a patient's email or phone now also clears them from the checkout details saved on their online payment requests (Razorpay), and the erasure report lists Payment gateways; the payment request kept and showed both (#1824).
- **GDPR / Integrations:** erasing a patient's email now also removes it from their webhook deliveries, including ones not sent yet, which go out without the address; the erasure report lists Integrations. A queued `budget.sent` webhook used to deliver the erased address afterwards (#1826).
- **Recalls:** Export CSV opens in Excel with accented patient names intact and writes reason, priority and status in the user's language, as the list shows them; they were stored codes such as `hygiene` or `pending` (#1828).
- **Quotes:** erasing a patient's email under GDPR also removes it from the quote send history; it stayed visible in each emailed quote's history, and the erasure report claimed only signed quotes kept an email (#1830).
- **GDPR / Online booking:** erasing a patient's email or phone now also clears them from the booking requests accepted for that patient and from the confirmation email sent for those requests, and the erasure report lists Online booking; both used to keep the data (#1832).
- **Patients:** the medical-history editor and the patient summary's Medical history card show allergy severity and type in the UI language ("Critical", "Drug"); they printed the stored codes ("critical", "drug", "(high)") (#1754).
- **Reports:** the Budgets report "By status" card shows sent quotes as "Sent" (translated) instead of the raw `sent` (#1756).
- **Notifications:** the patient's WhatsApp conversation shows each message's status in the interface language ("Delivered", "Received") and names reminders and confirmations by their type instead of internal codes such as `delivered` or `appointment_reminder` (#1758).
- **Treatment plans:** the "Log contact" channel options (Call, In person, Other) show in the user's language; they were in Spanish in every language (#1760).
- **Photos:** the gallery card, the photo viewer's badges and the before/after pair picker show translated labels ("Left lateral", "Intraoral", "Photo") instead of the stored codes ("lateral_left", "intraoral", "photo") (#1762).
- **Online booking:** a visitor who books in English at a Spanish-language clinic now also gets the appointment confirmation, and later messages, in English once reception accepts the request as a new patient; it used to arrive in the clinic's language (#1764).
- **Notifications:** push and SMS messages for patients whose language is not Spanish or English are sent with the English text; they used to be dropped (push) or sent empty (SMS) (#1766).
- **Copilot:** the assistant can find any stock item by name and page through the whole stock list and a month's recalls; it used to see only the first 100 items and the first 50 recalls (#1768).
- **Reorder:** purchase orders created from reorder suggestions no longer print the English note "Reorder suggestions" on the supplier PDF (#1770).
- **Copilot:** when the assistant passes a filter or option a tool does not have (a page number, a professional, a search term), the tool now refuses the call and names the options it has; it used to ignore it and answer as if it had applied it, e.g. page 1 again for "page 2" or the whole clinic's day for one professional (#1772).
- **Odontogram:** a filling recorded over caries stays blue after reloading the page ([#1723](https://github.com/dentalpin/dentalpin/issues/1723)).
- **Odontogram:** whole-mouth and whole-arch conditions are listed in the Diagnosis tab instead of leaving the card empty ([#1712](https://github.com/dentalpin/dentalpin/issues/1712)).
- **Selects:** a dropdown opens wide enough to read its options; a select sized to a short value (e.g. the refund modal's Reason on "Other") used to cut every longer option to a few letters ("Dupl…", "Trea…"). The refund modal's Method and Reason selects also take the full field width (#1710).
- **Patients:** saving a medical history that someone else changed meanwhile is refused with an explanation; it used to silently remove the allergies, medications or conditions they had added (#1780).
- **Lab orders:** the order list shows the work type in the UI language ("Crown", "Corona"); it showed the internal code ("crown", "orthodontic") (#1729).
- **Treasury:** an amount typed with a thousands separator and no cents (`1.250`, `1,250`) in a transfer, correction or opening balance is now 1250; it used to be stored as 1.25 (#1731).
- **Orthodontics:** the copilot can read a patient's orthodontic cases and register a control on one whose next control is not overdue yet; it used to find a case only when the control was late (#1733).
- **Two-factor authentication:** the sign-in code step, two-factor setup in the profile, the clinic two-factor policy page and the reset action on the users page are translated in German, French, Italian, Portuguese, Hungarian, Polish, Arabic, Hindi, Tamil and Telugu; they were shown in English (#1735).
- **Copilot:** the copilot's free-slot search subtracts every booking of the professional; with more than 500 appointments in the searched days it used to offer the times of the later ones as free (#1737).
- **Verifactu:** an invoice AEAT had registered but whose answer was lost is recognised on the resend; it was marked rejected and blocked issuing new invoices (#1789).
- **Expenses:** the expense list shows each row's category in the UI language; it showed the stored code (`rent`, `utilities`) (#1739).
- **Notifications:** the email server settings show the provider choices ("Console (development)", "Disabled") and the sender name example in the UI language; they were always in Spanish (#1741).
- **Documents:** the signature time on a signed or revoked consent PDF uses the clinic language's date order, like the rest of the page, instead of always day/month/year; consents signed earlier keep their stored PDF (#1743).
- **Copilot:** tasks, inventory items and stock adjustments, lab orders, expenses, purchase orders and receipts, reorder drafts and supplier reviews created through the copilot record the user who confirmed them; a task claimed through the copilot is assigned to that user instead of to nobody (#1745).
- **Documents:** a document the assistant generates (referral, certificate, prescription, radiology request) is printed in the clinic's communication language instead of always in Spanish (#1747).
- **Activity log:** issuing or cancelling a prescription and changing a lab order's status are logged with the staff member who did it instead of no one; the prescription entries on the patient timeline name them too (#1750).
- **Purchase orders:** the copilot can receive a delivery against a purchase order; the order details it reads now include the line ids the receive step needs (#1664).
- **Inventory:** a treatment marked performed and then deleted or set back to planned no longer counts as consumption in the reorder suggestions, so it no longer leads to a suggestion to order material that was never used (#1666).
- **Telephony:** a repeated or late call event from the phone system no longer puts a finished call back to "Ringing" or "Answered" (it used to reappear in the live view and pop up again); an answer reported after the hang-up turns a missed call into an ended one (#1668).
- **Telephony:** "Search patient" on an unknown caller opens the patient list searched for the caller's number instead of the full, unfiltered list (#1670).
- **Accountant export:** changing the period clears the preview, and Download exports only the period that was previewed; it used to export the new period while the old figures stayed on screen (#1674).
- **Patients:** the clinical alert chips in the patient header (allergy, pregnancy, anticoagulants, anesthesia reaction) are shown in the UI language; they were always in Spanish ("Alergia", "Embarazada", "Anticoagulantes") (#1676).
- **Clinical notes:** a photo or document attached while editing a note is linked to the note, as on a new note; it used to land only in the patient's documents while the edit said "saved". Editing a diagnosis note no longer offers "bind to tooth", which the edit never saved (#1678).
- **WhatsApp (Kapso):** a template mapped on the settings page is used for the patients of its own language (e.g. English for an `en_US` template) and sent with that language code, instead of always being saved as Spanish and "pending" while the page said mapped, which left non-Spanish patients without WhatsApp; the test message also uses the template's language (#1680).
- **Patient timeline:** an email or WhatsApp that failed and was retried shows one "failed" entry on the patient's timeline instead of one per attempt, followed by "sent" if a retry went through (#1682).
- **India GST:** an invoice can be issued again for a patient who has a national ID (e.g. Aadhaar) and no billing tax ID; it is issued as B2C, and the ID is no longer taken for the recipient GSTIN (#1684).
- **Notifications:** the quote email names each treatment in the language the email is sent in, like the attached PDF; it always used the Spanish name.
- **Telephony:** a call from a patient's secondary number (home, work, other) is linked to them when no patient has it as main phone and only one patient lists it.
- **Treatment plans:** the plan pipeline marks patients set to "Do not contact" and no longer offers Call / WhatsApp for them; their plans stay listed.
- **Reports:** the total of each treatment under "Top treatments" in the budget report takes off the quote's global discount, so it matches the quote totals and the summary card instead of showing more (#1638).
- **Billing:** "Total budgeted" on a patient's Administración tab counts a quote once even when it was resent or duplicated as a new version, instead of adding up every version (#1640).
- **Agenda:** in the week and day views, an appointment booked before opening or after closing time is shown on the calendar; the calendar adds the hours it needs instead of drawing it under the day header or below the last row (#1644).
- **Treatment plans:** the plan pipeline (follow-up tabs with the Call / WhatsApp buttons) no longer lists the plans of archived patients, and its totals no longer count them; restoring the patient brings the plans back (#1646).
- **Patients:** searching for a phone number also finds a patient by their secondary numbers (home, work, other), with the same spacing and country prefix rules as the main phone; after a data import the old landline sits there and found nobody (#1652).
- **Migration import:** a treatment imported as still pending can be completed from its plan; it used to have no session, so "Complete" always failed with "No pending sessions to complete". Imported treatment phases are now worth their share of the treatment price instead of 0.00, so completing one books that share. Re-running an import repairs pending items left without a session by an earlier import (#1654).
- **Notifications:** recording a visit that already happened no longer emails or messages the patient "your appointment is confirmed", and a confirmation or reminder still waiting to be sent is dropped once the appointment has started or is completed (#1656).
- **Copilot:** the morning briefing email shows the real number of overdue recalls and unanswered budgets instead of stopping at 30 and 20, lists up to 50 of each and says how many more there are; today's appointments no longer count cancelled or no-show appointments (#1549).
- **Recalls:** Export CSV on a patient's recall list (opened from the patient file) exports only that patient's recalls instead of every recall in the clinic, and the professional column shows the professional's name instead of an ID (#1551).
- **Leads:** the lead search finds a phone number whatever spacing, dashes, brackets or country prefix it was saved with, and finds a name typed in another order ("Ruiz Marta"), as the patient search does (#1553).
- **Recalls:** the next-recall card and recall history on a patient's summary now show recalls set from a treatment row, changed on the recalls list or added at appointment close-out, without reloading the page (#1557).
- **Telephony / NAV Online / SDI / Treatment plans / Documents:** changing the filter on the calls, NAV records, SDI records, treatment plans or documents list goes back to the first page instead of showing an empty list when you were on a later page (#1559).
- **Home:** coming back to Home shows current data; the unconfirmed-for-tomorrow list, today's appointment count and the overdue invoices used to stay as they were on your first visit of the session until you reloaded the page (#1561).
- **Billing:** a discounted quote line invoiced in parts now adds up to the quote; the invoice for the last remaining units takes what is left of the discount, so the parts no longer total a cent more or less than the patient signed (#1563).
- **Treatment plans:** only a draft plan can be deleted (not one whose quote was already accepted), and deleting it cancels its quote if that quote was not accepted yet; before, a deleted plan's sent quote stayed open and the patient could still sign it (#1565).
- **Budget:** in the quote PDF, a line with only its own discount no longer shows its total twice, once struck through; the struck amount now appears only when the global discount lowers it, as on screen (#1567).
- **Billing:** issuing an invoice for a quote that already has a payment no longer answers with an error; the invoice was issued and the payment applied, but reception saw a failure and a retry was refused (#1569).
- **GDPR:** erasing a patient's phone or email now also clears them from the leads converted into that patient and replaces the number on their call log, and the erasure report lists Leads and Telephony; both used to keep the data (#1571).
- **Recalls:** restoring an archived patient puts their recalls back on the call list with the status they had, so the dashboard counts them and the next visit links and closes them; recalls that were already in "Needs review" stay there (#1573).
- **Treasury:** a double click on Transfer or Correct no longer books the movement twice; the button shows a spinner while it saves, and after a transfer the form starts empty instead of keeping the previous accounts and amount (#1642).
- **Documents:** medical certificates, referrals, radiology requests and signed consents show the patient's identity document (DNI, NIE or passport) instead of an internal ID code; the row is left out when the patient has none (#1650).
- **Catalog:** the default VAT type can no longer be deactivated or switched off from its edit window, and an inactive VAT type can no longer be made the default; either left the clinic with no default VAT, so new treatments were saved without VAT (#1527).
- **Telephony / WhatsApp (Kapso):** an archived duplicate patient no longer stops a caller or a WhatsApp sender from being matched to the live patient, and calls and replies are never attached to an archived patient (#1525).
- **Notifications:** after WhatsApp or SMS is disconnected, the notification settings page can be saved again; it unticks the disconnected channel and falls back to email as preferred channel instead of failing every save (#1532).
- **Catalog:** editing a default veneer or reconstruction saves instead of being refused, and editing any treatment keeps its "Requires surfaces" switch and clinical category unless you pick another odontogram type (#1530).
- **Orthodontics:** the new-control form no longer offers a cancelled or no-show appointment as the patient's next appointment (#1537).
- **Agenda:** dragging an appointment to another time keeps its length; a 20-minute or 50-minute visit used to come back rounded down to the 15-minute grid, and a 10-minute one rounded up (#1531).
- **Notifications:** an appointment confirmation or reminder that was still waiting to be sent, or to be retried after an email or SMS outage, is no longer sent once the appointment is cancelled or marked no-show; before, the patient could get "confirmed" after "cancelled" (#1529).
- **Recalls:** a recall can no longer be added for an archived patient, from the patient file or the copilot, so no recall reminder is sent to them; an orthodontic control for an archived patient is still saved, without a next-control recall (#1526).
- **Budget / Payments:** the budget list's payment status (Cobro) filter combined with the search, validity or date range filter no longer misses older quotes in clinics with more than 1,000 budgets of that payment status (#1542).
- **Imaging:** restoring an archived patient brings back their imaging studies and annotations along with the X-ray files; studies and annotations staff had archived by hand stay archived (#1528).
- **Settings / Modules:** in Hindi, the module detail window's install, state-change and log dates use the Indian day/month order instead of the US month/day order (#1510).
- **Treatment plans:** the "Session cancelled" label is translated in Persian and Simplified Chinese; both locales were missing it, which failed the locale parity check on main.
- **Agenda:** a week with more than 500 appointments shows all of them; the week view used to stop after the 500th, so the later slots looked free (#1502).
- **Staff attendance:** the attendance page lists every punch of the day; on a day with more than 100 punches the earliest clock-ins used to be missing from the feed (#1503).
- **Reports:** the home Overdue tile and the billing report's overdue count no longer stop at 200 invoices; the amount covers every overdue invoice, and the report's list says when it shows only the 200 oldest (#1501).
- **SMS / WhatsApp (Kapso):** emptying the SMS sender number, the WhatsApp business account ID or the display number in settings clears it instead of keeping the old value behind a "saved" message (#1506).
- **Patients:** importing patients from a CSV file no longer queues a welcome message for every imported patient (#1508).
- **Treatment plans:** a treatment cancelled on the plan no longer comes back on a new quote made with "Generate budget", by confirming a reactivated plan, or by syncing the quote (#1507).
- **Settings:** the clinic two-factor authentication selects (policy and roles) have a fixed width, so their options are no longer cut to a few letters ("Obligatoria p…", "A…") while the current value is short or empty.
- **Users:** editing a user saves only the fields you changed, so imported staff with a placeholder email can be edited; a rejected value shows the server’s reason (#1446).
- **Media:** changing the type filter on a patient's Documents tab goes back to the first page instead of showing an empty list when you were on a later page (#1480).
- **Payroll:** the period detail page has a pager, so a period with more than 50 entries shows all of them; it used to show only the first 50 and hide the rest (#1460).
- **Treasury:** an account statement with more than 100 movements gets a "Load older movements" button; older movements used to be out of reach (#1483).
- **Payroll:** emptying a profile's base amount when editing clears it instead of keeping the old amount (#1485).
- **Budget / Payments:** the budget list's payment status (Cobro) filter combined with Status or Professional no longer misses older quotes in clinics with more than 1,000 unpaid budgets (#1487).
- **Razorpay:** when a UPI or card payment failed on the first try and the patient paid on the retry, the payment is now recorded instead of the request showing failed (#1005).
- **Catalog:** choosing "No odontogram mapping" when editing a treatment removes the mapping instead of keeping the old one (#1463).
- **Billing:** editing a draft invoice line now saves a changed treatment, tooth or surfaces; before, only the description and price changed and the line kept its old treatment and tooth on the draft and the PDF (#1465).
- **Billing:** emptying an invoice series' description in Settings > Invoice series and saving now removes it; the old description used to stay (#1492).
- **Payments:** refunded money no longer counts as collected on a quote (payments card, list chip, the *Cobro* filter) or as money on account; a partial refund is shared between the parts of the payment in proportion, as billing does (#1030).
- **Orthodontics:** the new-control form offers the patient's next appointment even when the patient has more than 100 appointments; the appointment choice used to be missing for them (#1504).
- **Billing:** money collected on a quote pays its invoices net of refunds: 1000 collected and 500 refunded now pays a later 500 invoice in full, instead of leaving it half paid; a refund of money not yet invoiced no longer reopens an invoice of that quote (#1030).
- **Catalog:** switching a per-surface treatment to another pricing strategy removes its surface prices, so the odontogram no longer marks it "Price by surface" (#1505).
- **Sign-in:** the 10-per-minute limit on session refresh now counts requests per user (or per client IP without a token); it was keyed on an un-awaited coroutine, so every request got its own bucket and the limit never applied (#1495).
- **Odontogram:** the treatment bar reloads the catalog each time it opens, so treatments created, renamed or deleted in Settings > Catalog show there without reloading the page; a deleted one is no longer offered, and a catalog seeded mid-session replaces the built-in fallback list (#1555).
- **Orthodontics:** uploading a photo from a case sheet works; every upload used to fail with "save failed" and nothing was attached to the case (#1648).
- **Expenses:** the category filter on the expenses list has an "All categories" item, so a picked category can be cleared without reloading the page (#1672).

## [2.13.1] - 2026-12-22

Security release. **Update as soon as you can:** 2.13.0 and earlier are
affected. No database migrations.

### Security

- **PDFs:** quote, invoice, prescription, purchase-order and document PDFs load only the images embedded in them; they no longer open files or web addresses found in their content. Text typed by staff or patients is escaped in the quote signature block and in invoices.

### Upgrade notes

- A document logo saved as a web address no longer prints. Upload the image in Settings instead.

## [2.13.0] - 2026-12-06

New: a public online booking page that clinics can embed on their own
website, a notification template editor, and the interface in Persian
(right to left) and Simplified Chinese. Also a long list of fixes: lists
and pickers that stopped at the first 50, 100 or 200 rows, migration
import refunds, clinical notes, purchase orders, and dates on the clinic's
day instead of UTC. Thanks @ZoliQua, @ricksesp, @BuiltByJL, @Shreyashgol,
@Nexreaper, @hirad121, @dentistfrankchen, @charlesmarafao, @tridev-tej and
@Aadithya-kl.

### Upgrade notes

- **Schedules:** a professional with no shifts now follows the clinic's
  hours and becomes bookable. Check anyone you had left empty on purpose
  and give them an absence instead (#1395).
- **Online booking:** split-host deployments must route public booking API
  requests on the page host or enable the frontend API proxy; Coolify
  enables it by default (#1304). The Caddyfile no longer sets
  `frame-ancestors` on `/p/booking/*`: the app sets it from the clinic's
  allowed embed origins (#936).
- **Database:** module migrations in documents (`doc_0004`), inventory
  (`inv_0003`), media (`med_0003`) and online_booking (`ob_0004`,
  `ob_0005`). Run `python -m app.cli db upgrade` as usual.

### Added

- **Online booking:** a public booking page at `/p/booking/<clinic>` served by the app itself, embeddable in an iframe on the clinic's website (allowed origins in settings). Settings cover visit reasons with duration, buffers and quotas, booking window and notice, per-contact limits, optional questions, privacy-policy link, logo, colour and texts, in all 12 languages (#936, thanks @ricksesp).
- **Notifications:** Settings → Notifications → Templates edits the email and manual WhatsApp copy per type and language, with a live preview in the clinic's layout, and restores the shipped text on request (#951, thanks @ricksesp).
- **Persian (`fa`) interface, stage 1 of 3 (#1329):** the core app at exact key parity with English, right to left from the locale's `dir`, Nuxt UI's Persian labels, and Gregorian dates with Latin digits through `intlLocale()`. The invoice, quote, prescription, purchase-order and document PDFs print Persian labels right to left. Module layers stay in English until stage 2; Persian as a clinic communication language comes in stage 3.
- Simplified Chinese (`zh-CN`) core UI translations and localized PDF labels, dates and a pinned Simplified Chinese Noto font for PDF rendering.

- **Documents:** consent templates and consents accept basic formatting (headings, bold, italic, bullet and numbered lists). The tablet signing page and the signed PDF show the same server-rendered result; HTML, links and images stay plain text; numbered lists keep the numbers typed (#1171).
- **Documents:** the public consent signing page asks for the signer's ID document (DNI/NIE or passport). It is required when signing as a guardian or representative (a missing one is refused with a 422), optional for the patient, and is stored on the consent evidence as ASCII letters, digits and `-./` (full-width forms and native-script digits are converted, spaces removed; other characters are refused with a 422), printed next to the signer name in the signed PDF and returned by the staff evidence endpoint. Migration `doc_0004` adds the nullable `consent_evidence.signer_id_document` column; consents signed before it are unaffected. GDPR erasure retains it with the rest of the signature evidence (#1171).
- **Online booking:** the embedded booking page reports its height to an allowlisted parent so the host page can resize the iframe; HTTP loopback URLs are accepted in development only (#1296).

### Changed

- **Schedules:** a professional with no shifts on any day now follows the clinic's hours instead of showing as off every day. **Check any professional you had left empty on purpose:** they become bookable; add an absence instead (#1395).
- **Orthodontics:** pausing a case takes the patient off the recalls call list; resuming it puts them back (#1429).
- **PDFs and email:** one `RTL_LOCALES` list in `app.core.pdf_locales` sets the text direction of the PDFs and of the email base layout, so a right-to-left language is added in one place; Arabic output is unchanged (#1329).
- **Online booking:** the public booking page takes its text direction from the locale's `dir` in `nuxt.config.ts` instead of checking for Arabic by name (#1329).

- **Frontend:** dates, times and amounts format through a shared `intlLocale()` helper, so a language can pin its calendar and digits (groundwork for the Persian locale, #1329); no change for any shipped language.
- **Online booking:** split-host deployments must route public booking API requests on the page host or enable the frontend API proxy; Coolify enables it by default (#1304).

### Fixed
- **Online booking:** a validation error in the public page settings shows the field and reason instead of an unrelated error; the page has accessible contrast on accent colours, labelled controls and an explained disabled button (#1293, #1295).
- **Online booking:** a patient created by accepting an online request no longer gets the generic welcome message on top of the appointment confirmation (#1294).
- **Online booking:** asking for availability far in the future answers with no slots instead of a server error (#1101).
- **Migration import:** imported patients and appointments no longer queue welcome and appointment confirmation messages (#1445).
- **Copilot:** appointment times from the agenda tools come in the clinic's time zone, and the model is told the clinic's date and time each turn, so "today" and "tomorrow" resolve on the clinic's calendar (#1104).
- **Search:** typing `%` or `_` in a search box matches it literally instead of listing every row (#1245).
- **Dates:** a payment, budget or orthodontic case created without a date gets the clinic's day, not the server's UTC day; an orthodontic control's next due date counts from the clinic's day (#1301, #1303).
- **Reports:** the billing summary counts paid amounts on the payment date, like the payment method breakdown on the same page (#1313).
- **Recalls:** moving a recall to another month keeps its exact due date in the new month (#1430).
- **Billing:** creating a new default invoice series unsets the previous default of the same type (#1388).
- **Periodontogram:** sending `null` for a required yes/no field is refused (422) instead of failing with a server error (#1390).
- **Media:** re-pairing or deleting a before/after photo clears its old pair link (#1392).
- **Brazilian Portuguese:** the two-factor screens are translated and several grammar errors are fixed (#1387, thanks @charlesmarafao).
- **India GST:** with "Show SAC codes on invoice" on, the issued invoice PDF prints each line's SAC code (as it was at issue); with it off, the codes stay hidden. The switch had no effect before (#1344).
- **Recalls:** changing a recall's reason through the API to one the patient already has an active recall for is refused, instead of leaving the patient on the call list twice for the same reason (#1453).
- **Lab orders:** each order in the list has a **Details** button that shows everything entered for it (tooth, impression, antagonist, shade, notes, received date); these were stored but never shown again (#1428).
- **Migration import:** a patient whose source email is malformed is imported without it, with an import warning showing the original text, so the patient can still be edited afterwards (#1448).
- **Migration import:** a refund of a payment that was split across family members is now split across the same members in the same proportions, instead of being charged in full to one of them and leaving their payment negative. A refund larger than the original payment is skipped with a warning (#1450).
- **Media:** the patient photo gallery has a *Load more* button, so photos older than the newest 60 can be opened and used as before/after partners (#1457).
- **Recalls:** the monthly call list pages through every recall of the month and shows the total; it used to show only the first 50 and hide the rest (#1456).
- **Migration import:** the catalog mapping review has a pager, so a legacy catalog with more than 200 treatments can be reviewed in full; before, only the first 200 proposals were listed (#1458).
- **Purchase orders:** renaming a supplier in its edit dialog saves the new name; it used to report the update and keep the old name (#1462).
- **Documents:** restoring an archived patient no longer brings back the photos, X-rays and documents staff had deleted; only the ones archived together with the patient return (#1471).
- **Migration import:** refunds are no longer dropped when their source ID happens to sort before the original payment's, so imported patients stop showing credit they were already paid back (#1449).
- **Inventory reorder:** correcting an item's stock count no longer counts as usage, so fixing a mistyped stock level stops inflating the reorder point and suggested quantity (#1360).
- **Staff tasks:** cancelled tasks are listed after open and claimed work, with the done tasks, instead of at the top of the board by due date (#1364).
- **Inventory reorder:** an item whose stock has dropped exactly to its minimum, and so shows as low stock, now appears on the Reorder screen instead of only after one more unit is used (#1361).
- **Treasury:** clearing an account's name or active flag with an empty value is refused as invalid input (422) instead of the misleading "An account with this name already exists" error (#1365).
- **Catalog:** Settings > Catalog and the Sistema TS settings list every treatment instead of stopping at the first 100, so the surgery, prosthetic and aesthetic items of the default catalog appear again (#1371).
- **Treatment consumables:** deleting a performed treatment, or setting it back to planned, puts its consumables back in stock, and performing it again deducts them again (#1359).
- **Catalog:** searching treatments for "es", "en" or "fr" no longer lists every item; the search matches the treatment names in any language and the code, not the language keys (#1374).
- **Billing / Budgets / Payments:** the invoice, budget and payment list searches find a patient by first and last name in either order ("Daniel García" or "García Daniel") and by part of a double surname, as the patient list does (#1372).
- **Patients:** searching for a phone number finds the patient whatever spacing, dashes, brackets or country prefix the number was saved with, and the duplicate-phone warnings in the new-patient form and the lead convert drawer recognise the existing patient again (#1373).
- **Budget:** typing in the budget list's Professional filter now narrows the options to the matching names (or emails) instead of always listing every professional (#1376).
- **Schedules:** opening a professional's schedule in Settings no longer marks them off every day when they have no hours of their own; they keep the clinic's hours until a schedule is saved (#1395).
- **Medication catalog:** a medication name pasted with a trailing tab or non-breaking space is saved trimmed, so adding it again shows the "already exists" error instead of a server error, and a blank name is rejected (#1397).
- **Lab orders:** an order moved out of Received no longer keeps its receipt date, and an expected or received date earlier than the sent date is refused (#1398).
- **Clinical notes:** the note popover on odontogram and treatment plan rows shows each note's author instead of "Unknown author" (#1402).
- **Contacts:** the contact directory has a pager, so contacts after the first 100 can be reached without searching (#1404).
- **Clinical notes:** an admin can edit and delete a note written by another user from the patient summary, diagnosis sidebar, treatment, appointment and plan note lists; the buttons showed for the author only, although the API allows admins (#1403).
- **Activity log:** generating a document is logged as done by the user who generated it, not the document's author, and a consent the patient signs on the public link is no longer logged as done by the staff member who prepared it (#1409).
- **Agenda:** a change made right after opening an appointment, such as a new duration, is no longer undone when the editor finishes loading, and saving keeps it (#1406).
- **Documents:** editing a prescription, certificate, referral or radiology request checks its content the same way creating one does, so a prescription can no longer be saved with a medication line that prints as "-" on the PDF (#1410).
- **Clinical notes:** notes written on a treatment that was later removed from its plan, or on a deleted plan, stay in the patient's notes feed, marked as removed (#1401).
- **Purchase orders:** the supplier and item pickers on the order and vendor-item forms search as you type, so suppliers and inventory items past the first 100 can be ordered and linked (#1375).
- **Activity journal:** the event-type filter offers every event the log records; generated documents, issued and cancelled prescriptions, clock punches and treasury transfers and corrections could not be selected (#1412).
- **Documents:** a medical certificate's PDF prints the period it covers (valid from / valid until), and the document form has the two date fields (#1411).
- **Activity log:** a quote the patient accepts on the public link is no longer logged as accepted by the staff member who created it (#1420).
- **Documents:** a prescription's per-medication notes (for example "take with food") print on the PDF under the drug name; they were saved but never printed (#1425).
- **Orthodontics:** finishing or transferring out a case cancels the patient's pending next-control recall, so the patient no longer stays on the recalls call list; reopening a finished case brings the recall back (#1429).
- **Imaging viewer:** deleting an X-ray file now archives its study and the study's annotations, so the patient's study list no longer shows a study that opens as "Study not found" (#1432).
- **Orthodontics:** the case sheet shows the case's orthodontist, diagnosis notes and the reason given at the last status change, and each control shows its aligner number and "other procedures" (#1426).
- **Media:** a deleted photo or document no longer shows on the notes and records it was attached to, and can no longer be attached, paired or edited; pairing a photo with itself is rejected instead of failing with a server error (#1431).
- **Recalls:** the call-list row opens its logged attempts (date, who, channel, outcome and note), so a note like "call back after 18:00" is visible to the next person working the list (#1427).
- **Treatment plans:** the draft plan card in the patient's Clinical tab offers Confirm instead of an "Activate" button that always failed (#1332).
- **Purchase orders:** the order PDF rounds each line amount to the cent before adding it up, so the total equals the sum of the printed rows when quantities are fractional (#1362).
- **Purchase orders:** the order PDF's header date uses the clinic's time zone, so it no longer shows the next or previous day for orders created late or early in the day (#1341).
- **Billing:** a new default payment term saved in Settings > Billing > Preferences is pre-filled on the next new invoice without reloading the page (#1343).
- **Supplier ratings:** a delivery received on the evening of its due date now counts as on time in clinics west of UTC, and a delivery received the next morning counts as late in clinics east of UTC (#1340).
- **Treatment plans:** a plan whose treatments were all done before the patient accepted the quote now completes on acceptance instead of staying active (#1335).
- **Treatment plans:** closing a plan now cancels its unsigned quote, so the patient can no longer accept a quote for a plan the clinic closed (#1333).
- **Treatments:** marking a planned treatment performed on the odontogram books the price the patient accepted on the quote, discounts included, the same as completing it in the plan. It booked the undiscounted catalog price (#1334).
- **Agenda:** the kanban professionals strip no longer shows everyone as off while the clinic's date differs from UTC's, and shows a professional between two shifts as on break (#1338, #1339).
- **Settings:** emptying the clinic's phone, e-mail, street, city or postal code in Clinic info now clears it, so it stops appearing on documents and patient messages (#1342).
- **Treatment plans:** after an active plan's accepted budget is cancelled, the regenerated budget no longer re-quotes finished treatments, and its prices and discounts now reach the remaining sessions (#1337).
- **Billing / Accountant export:** a refund of one payment covering several invoices is split in cents that add up to the refund, and the invoice pages and `cobros.csv` show the same split (#1315).
- **Payments reports:** the daily "Cash collected" chart and the collection trend no longer skip days without payments, so points sit at their real dates (#1317).
- **Reports:** the billing dashboard's Pending no longer drops when a paid invoice is credited; it now matches the aging card (#1312).
- **Reports:** the quote acceptance rate per professional now uses the same accepted / (accepted + rejected) formula as the clinic card, so drafts no longer pull it down (#1314).
- **Reports:** "New patients" no longer counts a missed (no-show) appointment as the patient's first visit (#1316).
- **Recalls:** a missed appointment (no-show) puts its recall back on the call list instead of leaving it scheduled for ever (#1308).
- **Online booking:** cancelling or moving an accepted online booking now frees its day's quota, and a moved visit counts on its new day (#1310).
- **Copilot:** the morning digest no longer adds a new "Copilot digest" agent and session every day (#1277), and the Pending drawer no longer goes empty after about 50 opens or several opens within a minute until the server restarts (#1319).
- **Recalls:** hygienists, assistants and receptionists can set a recall from a treatment-plan item; the bell answered "Access denied" before (#1272).
- **SDI (Italy):** the SDI files page no longer shows "Access denied" to dentists and receptionists, and receptionists see "Send now" when the practice uses PEC (#1275).
- **NAV Online Számla:** credit notes are reported with per-line modification references and the right modification index, and a partial credit note goes to NAV as MODIFY instead of STORNO (#1069).
- **Notifications:** an invalid reminder "hours before" value is rejected on save, and one clinic's bad setting no longer stops appointment reminders for other clinics (#1243).
- **Notifications, webhooks:** a message or webhook interrupted by a restart while sending is now retried instead of staying "sending" forever (#1280).
- **Budget settings:** saving an empty value for the quote validity or plan auto-close days is rejected with 422; a value already stored that way no longer breaks the settings page or stops plan auto-close for every clinic (#1276).
- **Verifactu:** non-admin staff no longer see an "Access denied" toast on every page load, every minute, or on every invoice they open (#1269).
- **Verifactu:** the certificate-expiry reminder email now arrives every day instead of skipping days at random (#1278).
- **Settings:** a dentist, who holds `agenda.cabinets.write`, can now add, edit and delete cabinets under Settings → Workspace → Cabinets; the actions were shown to admin only (#1274).
- **Billing:** dentists, who hold `billing.admin`, now see the Invoice series settings page and can create, edit and reset series (#1273).
- **Treatment plans:** the plan screen only offers the actions your role may perform (Confirm needs `plans.confirm`, Cancel plan `plans.close`, Reactivate `plans.reactivate`, edits `plans.write`), and assistants and receptionists can edit plans from the patient file again (#1270).
- **Patients:** a receptionist no longer gets an "Access denied" toast when opening a patient (#1268).
- **Recalls:** recall interval settings must be 0 to 60 months; a negative or huge value is rejected instead of producing an overdue suggestion or a server error (#1244).
- **Deploy:** the production frontend build no longer runs out of memory. Production sourcemaps are off (nothing consumes them) and the build heap is 7 GB, in the Coolify image and the CI e2e job.
- **Documents:** a cancelled edit of a prescription's medications no longer comes back when the document is reopened (#1232).
- **Agenda:** Settings → Cabinets can deactivate and reactivate a cabinet, deleting one with appointments now says to deactivate it, and an inactive cabinet is no longer offered or bookable (#1237).
- **Agenda:** an appointment can no longer be saved ending at or before its start time; reports no longer count negative hours from new bookings (#1242).
- **Budget, Billing:** a percentage discount above 100 % is refused instead of turning a budget or invoice negative (#1241).
- **Budget:** the "Line total" shown when adding a treatment to a quote now includes the treatment's VAT and never goes negative, matching the line that gets added (#1235).
- **Agenda:** changing the patient in the appointment modal clears the previous patient's treatments instead of failing on save (#1234).
- **Catalog:** "New treatment" opens empty instead of prefilled with the last created item, and cancelled edits in the catalog and odontogram treatment modals no longer come back (#1233).
- **Catalog:** creating or editing a per-surface treatment (e.g. the seeded composite filling) saves instead of failing with a server error; a negative tier price, a tier outside 1–5 or a price with more than two decimals is rejected (#1240).
- **Medical reference:** a deactivated interaction or contraindication can be added again; it comes back with the new risk note and its patient warnings return (#1236).
- **Payments:** pressing Enter twice in the record-payment modal no longer records the payment twice (#1230).
- **Documents:** "New document" opens empty instead of prefilled with the previous patient's document, and cancelled edits no longer come back (#1232).
- **Notifications:** pressing Enter twice in the patient WhatsApp reply box no longer sends the message twice (#1231).
- **Notifications:** dates in patient emails and WhatsApp texts use the patient's language format (for example `14.01.2026` in German, `2026. 01. 14.` in Hungarian) instead of always `dd/mm/yyyy` (#1211).
- **Online booking:** the logo field in the public page settings is labelled "Logo" and its button says "Upload PNG, JPG or WebP" instead of repeating the same text twice (#1226).
- **Budget:** "New budget" opened from the patient card now preselects that patient instead of asking for it again (#1221).
- **Agenda:** the patient check-in page shows its confirm button, hint and too-early/too-late messages in Arabic, Hindi, Tamil and Telugu instead of English (#1217).
- **Treatment plans:** completing an appointment with a planned item of an active plan ticked as done now completes its next session, books its revenue and, on the last session, marks the treatment performed on the chart (#1185).
- **Online booking:** the rejection email is sent in the language the visitor booked in, like the confirmation (#1208).
- **Copilot:** write tools for imaging studies, patients, leads, prescriptions and partial erasure now validate like their REST forms; prescription drafts use the clinic's language and the erasure audit names the confirming user (#1187).
- **Reports:** the invoice aging section no longer lists issued credit notes as receivables of their own; each invoice counts net of its credit notes (#1201).
- **Notifications:** the quote email shows the custom message in every language and links to the public page where the patient accepts and signs (#1205, #1206).
- **Notifications:** the appointment reminder's check-in button now appears for Brazilian Portuguese and is translated in Arabic, Hindi, Tamil and Telugu (#1207).
- **Notifications:** patient emails get a subject in the patient's language (e.g. "Appointment reminder - <clinic>") instead of "Notificación: appointment_reminder" (#1204).
- **Billing:** turning on yearly reset for an invoice series mid-year no longer restarts its numbering at 1 and blocks issuing on duplicate numbers (#1184).
- **Orthodontics:** editing the next-control interval of the latest control now moves the review recall (#1186).
- **PDFs:** invoice, quote, document and purchase-order PDFs print dates in the PDF language's own format (e.g. `2026. 11. 26.` in Hungarian, `26.11.2026` in German and Polish) instead of always dd/mm/yyyy (#1180).
- **Patient timeline:** entry headings on the Activity tab now show in the user's language instead of always in Spanish; entries recorded before this change keep their Spanish heading where it embeds a name (#1174).
- **Notifications:** appointment and quote messages queued by the copilot now include the clinic details, date, time and amounts, and are refused without the appointment or quote (#1181).
- **Billing:** credit note PDFs no longer print a Spanish "Rectificación de factura" note in every language (#1179).
- **Payments:** the copilot refuses a payment allocated to a budget without saying which budget, instead of failing the confirmation with a database error (#1183).
- **Documents:** the copilot no longer creates a document from content that the documents screen would reject, such as a prescription whose medications are plain text (#1182).
- **Treatment plans, catalog:** plan totals, the catalog sessions sum and price input suffixes follow the clinic currency instead of a hardcoded € (#1178).
- **Copilot:** amounts show in the clinic's currency instead of euros, and counts like the number of patients no longer show as money (#1177).
- **Dates west of UTC:** the patient Info card's date of birth and age, recall months, orthodontic overdue flags and invoice overdue flags no longer show or switch a day (or a month) early in browsers behind UTC (#1176).
- **Dates:** the patient timeline, quote signature card, date of birth and Verifactu signing time are formatted in the UI language, not English or Spanish (#1175).
- **Treatment plans:** the pipeline rows show the Call and WhatsApp buttons again (#1161).
- **Billing / GDPR / Inventory / Leads / Patients / Patient clinical / Payroll / Staff tasks:** an explicit null on a required update field (33 fields, e.g. patient first name, lead status, payroll entry gross) is now refused with a 422 instead of a 500 or a wrong 409 (#1151).
- **Notifications:** a reminder sent by hand from the appointment now includes the check-in link (#1156).
- **Patient timeline:** clinical and administrative notes written on an appointment now appear on the patient's timeline (#1155).
- **Payments:** revenue from completed treatment-plan sessions is now credited to the professional who completed the session in the "By professional" report; sessions completed before this fix stay under no professional (#1152).
- **Notifications:** the recall reminder email shows the clinic phone (with its call-to-book button) and address; cancellation and budget emails show the clinic address in the footer (#1154).
- **Notifications:** patient emails end with the footer in their own language instead of Spanish, and the welcome email no longer shows made-up opening hours (#1153).
- **Billing:** the invoice Send dialog no longer says the patient has no phone; WhatsApp is offered when they have one (#1160).
- **Online booking:** booking can be switched off again after its assigned professional left the clinic (#1149).
- **Recalls:** a snooze note now shows the clinic's date and who wrote it, not the UTC date and a user ID (#1148).
- **Odontogram:** the Diagnoses card on the patient summary shows the tooth number and surfaces of each pending treatment (e.g. "Corona #16") instead of only the treatment name (#1162).
- **Copilot:** the Pendientes tab now says when a group has more items than it shows ("Showing 20 of 35 · See all") and links to the full list, instead of silently stopping at 30 recalls and 20 budgets (#1137).
- **Notifications:** quote and invoice emails show amounts in the clinic's currency with the language's separators (e.g. `1.300,00 €`, `€1,300.00`, `₹1,300.00`), and invoice emails are queued again (#1133).
- **Notifications:** a pt-BR clinic or patient gets the Portuguese (pt) template instead of a failed send, for example the online booking rejection email (#1136).
- **Prescriptions / Orthodontics / Patient segments:** an explicit null on a required PATCH field (template items or name, control procedures, case appliance type, segment name) is now refused with a 422 instead of breaking the list with a 500 or answering a wrong 409 (#1134).
- **Payroll:** amounts with more than two decimals are refused instead of being stored as an unbalanced entry (#1138).
- **Razorpay:** a refund confirmation from Razorpay for a refund DentalPin had already marked failed no longer makes Razorpay retry the webhook forever; the refund stays failed and the event is recorded as a webhook error (#1132).
- **Recall reminders:** the reminder email names the recall reason in the patient's language instead of its internal code, and Brazilian Portuguese emails show the month in Portuguese (#1135).
- **Auth:** a login landing in the browser while a page was still loading no longer loses the readable session cookie and bounces back to the login screen; the app now only reads `dp_csrf` and never writes it (#928).
- **Budget:** a sent quote gets one reminder 7 days and one 14 days after it was sent, instead of one every 5-6 days counted from the day it was drafted (#1115).
- **Budgets:** resending an expired quote no longer creates a draft that is already expired; resend and duplicate start the validity window today (#1113).
- **Patients / expenses:** the CSV import accepts files with a trailing `,,,` line or a padded header name instead of failing (#1114).
- **Backups:** new `python -m app.cli db restore` restores a `db backup` dump with the backend image's `pg_restore`; the documented restore used the `db` service's PostgreSQL 15 `pg_restore`, which cannot read the newer dumps (#1066).
- **Modules:** a forced uninstall now includes the tables of still-installed dependent modules in its pg_dump backup; the branch downgrade drops them too (#1067).
- **Billing:** the New invoice page's row totals and summary now take line discounts into account, matching the draft that gets saved (#1032).
- **Payments:** the payment list search and multi-method filter now cover every payment, and the pager counts only the matches (#1033).
- **Billing:** A draft invoice PDF shows the patient's billing name, tax id and address instead of "None" (#1103).
- **Online booking:** the public booking page stops offering times and taking requests for a professional who was deactivated or removed from the clinic (#1100).
- **CI:** a new push to a pull request cancels that PR's older run, so superseded runs no longer hold the queue; push runs on `main` are never cancelled (#1072).
- **Activity journal:** a clock punch an admin records for a team member is now logged as done by the admin, not by the member (#1102).
- **Budget / Payments:** the budget list's payment status (Cobro) filter finds paid and partly paid budgets older than the newest 1,001, and warns about truncated results only when more than 1,000 budgets match (#1459).
- **Catalog:** editing a treatment with sessions (even only its price) keeps the session names in the other languages instead of deleting them, so treatment plans of a Spanish clinic no longer show the English names after an English-language edit (#1464).

## [2.12.0] - 2026-11-23

New: staff two-factor authentication with a per-clinic policy, a patient
access log, informed consent signed on a tablet, online booking requests
with a reception inbox, first-visit intake, and a manual WhatsApp delivery
tray. Historical invoices from a migration are now read-only records. Also
a long list of fixes: dates on the clinic's day instead of UTC, double
clicks and concurrent writes, and fiscal edge cases in Italy, Hungary and
Spain. Thanks @ricksesp, @ZoliQua, @lamanji, @ahmadalzaro1 and @hirad121.

### Upgrade notes

- **Staff 2FA (optional):** set `MFA_ENCRYPTION_KEY` (a Fernet key, see
  `.env.example`) before enabling TOTP, and back it up: losing it locks out
  every enrolled authenticator. On Coolify, add the variable in the UI.
  Key rotation and recovery: `docs/workflows/staff-mfa.md`.
- **Database:** three core migrations (`0010` staff MFA, `0011` patient
  access log, `0012` MFA CLI audit) and module migrations in billing
  (`bil_0007` historical invoices), documents (`doc_0002`, `doc_0003`
  consent), gdpr (`gdpr_0005`) and notifications (`notif_0009`). Run
  `python -m app.cli db upgrade` as usual.
- **New optional modules** (`online_booking`, `patient_intake`,
  `whatsapp_manual`) ship uninstalled; install them from Settings →
  Modules if wanted.

### Added

- **Staff two-factor authentication (#902, #915).** Staff can enrol a TOTP
  authenticator, and each clinic can require it. Deployment operators can
  reset an account with `python -m app.cli mfa reset` (audited, sessions
  revoked); Users shows the reset action for accounts with an enrolled
  factor. The backend validates configured MFA keys at startup.
- **Patient access log (#903, #914).** Staff reads of patient records,
  medical history, notes, odontograms, documents and PDFs are logged. A
  patient *Access log* tab and *Settings → People → Patient access log*
  list them with CSV export, gated by `gdpr.access_log.read`. Retention
  defaults to five years per clinic.
- **Informed consent on a tablet (#906, #982, #983, #1063, #1074).**
  Clinics create consent templates under *Settings → Clinical → Consent
  templates*, issue a 30-minute single-use signing link from the patient
  record, and keep signed and revocation PDFs as evidence. Templates can
  be archived. Translated into all 12 locales.
- **Online booking requests (#913).** New optional `online_booking`
  module: public slot list and booking requests with a reception inbox to
  accept or reject them, with confirmation emails. Agenda writes are now
  serialized per clinic so both writers never double-book (#937).
- **First-visit intake (#916).** New optional `patient_intake` module:
  locale-specific first-visit forms, verified representative data, and
  review by reception and clinicians before answers reach the patient
  record. Consent provenance is stored in the GDPR ledger.
- **Manual WhatsApp delivery tray (#880, #885, #886).** New optional
  `whatsapp_manual` adapter for clinics whose staff send WhatsApp
  messages themselves: staff open a pre-filled draft and declare it sent,
  and the patient timeline records it. Notifications gained deferred
  delivery and per-clinic adapter selection; withdrawing consent cancels
  pending drafts.
- **Historical invoices (#900).** Invoices imported from another system
  keep their original date, number and amounts, show a *Historical* badge,
  and are read-only: outside VeriFactu, the accounting export, collections
  and aging.
- **Imaging viewer:** ROI statistics over a rectangle, in native pixel
  values that do not change with the window (#1011, thanks @lamanji).

### Changed

- **Integrations:** a webhook subscription is auto-disabled after 25
  consecutive failures instead of 10, about a day of downtime (#931,
  thanks @hirad121).
- **Budget:** the signature canvas is shared between flows and draws
  where the finger touches on high-DPI tablets (#882, #883); the unused
  in-clinic accept modal is gone (#904). Signed budget PDFs store their
  SHA-256 fingerprint and the footer no longer overlaps the text (#901).
- **Appointments:** editing an appointment keeps its saved duration even
  when it is not one of the presets (#930).

### Fixed

- **Budget:** downloading a signed budget PDF from the public link works
  again instead of answering 500 (#884).
- **Migration import:** opening balances keep their description, and
  imported invoice lines link to catalog items (#879, #881).
- **Patient timeline:** appointment and orthodontic events created with a
  new patient are recorded instead of failing on the foreign key (#948,
  thanks @ahmadalzaro1).
- **Notifications:** two dispatcher ticks can no longer send the same
  message twice (#1075).
- **CI:** the images-health alert comments once instead of daily and only
  closes on a verified pass (#949, thanks @ahmadalzaro1).
- **Italy (SdI):** receipts can no longer be lost when the PEC poll or the save fails (#1079).
- **Agenda:** the mobile + button books on the day being viewed (#1037).
- **Treatment plans:** search works in the list and finds full names in the pipeline (#1038).
- **Odontogram:** past charts in the History tab show performed treatments (#1065).
- **Notifications:** skipped reminders no longer flood the patient's thread and hide new messages (#1036).
- **Notifications:** a rescheduled appointment gets a reminder for its new time (#1035).
- **Documents:** a failed signature submit no longer discards the signature and claims the link was used (#1042).
- **Documents:** signed consent PDFs include the title the patient signed (#1040).
- **Documents:** the PDF footer no longer prints over the text of full pages, signed consents included (#1039).
- **Patients:** an incomplete emergency contact or guardian is refused instead of reported as saved, and a failed load can't delete the stored one (#1064).
- **Email:** a clinic's SMTP mail is sent from the sender configured by the clinic (#1052).
- **Accounts:** a password over bcrypt's 72 bytes is refused with a message instead of failing with a server error (#1051).
- **Billing:** a treatment added to a manual invoice gets its own VAT instead of the exempt default (#1028).
- **Inventory:** editing an item's details no longer writes back an out-of-date stock quantity (#1050).
- **Verifactu:** a credit note of a simplified invoice is sent as R5 instead of an invalid R1 that blocked invoicing (#1049).
- **Italy (Sistema TS):** refunds are sent with their expense lines (#1048).
- **Italy (SdI):** discounted lines with a quantity above one no longer fail check 00423 (#1047).
- **NAV Online Számla:** a cancellation is reported with negative amounts; it went out positive, as a second sale (#1046).
- **Treatment plans:** reactivating a closed plan brings its planned treatments back to the odontogram (#1034).
- **Patients:** editing the medical history can no longer wipe it after a failed load or carry an entry into another patient, and Cancel discards the changes (#1045).
- **Recalls:** a snoozed recall is no longer closed by the appointment it was linked to (#1010).
- **Integrations:** webhook deliveries of a paused subscription stop retrying after their attempts (#1009).
- **Copilot:** free-slot search no longer offers times that have already passed today (#1008).
- **Orthodontics:** a back-dated control leaves the current wires and the next control date to the latest one (#1007).
- **Documents:** an edited document no longer serves the PDF of its previous content (#1006).
- **Agenda:** saving an appointment no longer deletes its visit notes, and works after a linked treatment was completed (#1017).
- **Billing:** a 0-day payment term is no longer turned into 30 days, and clearing a draft's due date or notes works (#1016).
- **Downloads:** patient files and invoice PDFs with names outside latin-1 download instead of failing with a server error (#1015).
- **Odontogram:** performing a multi-tooth treatment books its price once, not once per tooth (#1014).
- **Billing:** a credit note of a discounted line credits what was billed instead of 0.00, and the Italian e-invoice keeps its discount (#1013).
- **Recalls:** the *Due this week* counter now counts the current week (Monday to Sunday, clinic time) instead of the whole month (#1004).
- **Email:** the clinic address in the email footer prints as one formatted line instead of a raw dict, and subjects no longer show HTML entities such as `&amp;` (#1043).
- **Treatment plans:** adding a treatment that already sits on a plan now shows which plan holds it instead of failing with a server error (#1073).
- **Online booking:** accepting a request as a new patient requires a surname, so the patient record stays editable (#1044).
- **Auth:** a staff member removed from the clinic can be added back by creating the user again with the same email; the account comes back with its old password and sessions revoked, and an account that still belongs to another clinic is not attached (#1068).
- **Billing:** an issued credit note is no longer listed or counted as an overdue invoice (#1090).
- **Copilot:** a confirmed action stays saved when the AI reply after it fails; confirming again does not repeat it (#1093).
- **Periodontogram:** teeth marked missing or extracted in the odontogram are no longer counted as present, so BoP, plaque and mean CAL are correct (#1091).
- **Documents:** the consent preview generated from the patient card now uses the interface language instead of always Spanish (#1041).
- **Patients:** saving demographics or billing no longer erases an address without a street (#1092).
- **Expenses:** the CSV import no longer reads a thousands separator as a decimal point; `1.200` is 1200, not 1.20 (#962).
- **Medical reference:** a deactivated medication, allergy, disease or surgery can be added again from the patient form; it comes back with its interaction warnings (#963).
- **Telephony:** outbound calls are linked to the patient dialled and no longer pop up as incoming calls from the clinic's own number (#964).
- **WhatsApp (Kapso):** a reply from a phone number shared by several patients is recorded instead of failing, and is no longer attached to an arbitrary family member (#965).
- **Prescriptions:** a line added after applying a template keeps its place on the prescription and its PDF (#966).
- **Recall reminders:** the reminder names the month in the patient's language, not always in English (#975).
- **API:** a `PATCH` that sends `null` for a required field returns 422 naming the field instead of a 500, in expenses, contacts, medication catalog, suppliers, lab orders and supplier ratings (`app.core.schemas.NotNull`) (#976).
- **WhatsApp (Kapso):** one clinic saving another clinic's phone number id no longer cuts off that clinic's replies and delivery receipts (#972).
- **Telephony:** a call from a foreign number or an internal extension is no longer linked to a patient whose number merely ends in the same digits (#973).
- **Expenses:** one unreadable date in a CSV import is reported on its row instead of rejecting the whole file (#974).
- **Prescriptions:** a template line that carries a catalog reference is saved instead of failing with a server error (#984).
- **Lab orders:** an order can no longer be sent to a supplier or another non-lab contact; the API and the copilot tool now apply the form's rule (#985).
- **Telephony:** an unanswered call reported by the PBX as ended now reaches `call.missed` subscribers (#986).
- **Leads:** discarding or reopening a converted lead no longer lets it be converted into a second, duplicate patient (#987).
- **Accounting export:** refunds appear in `cobros.csv` as negative rows instead of the refunded money staying listed as collected (#988).
- **Orthodontics:** editing a control no longer links another patient's appointment or an arbitrary session, and no longer changes controls of a closed case (#990).
- **Schedules:** a shift inside another no longer shows the rest of the day as closed; overlapping shifts are refused when saving (#991).
- **Inventory reorder:** generating orders with a repeated item no longer leaves half the purchase orders created behind an error (#992).
- **GDPR:** a reopened data-subject request no longer keeps its resolution date (#993).
- **Payments:** amounts with more than two decimals are refused instead of being stored so that a payment's allocations no longer add up to it (#989).
- **Purchase orders:** two receipts recorded at the same moment no longer book the stock twice or receive more than was ordered (#952).
- **Staff attendance:** a double tap on Clock in/out stores one punch, not two of the same kind (#953).
- **Leads:** a double click on Convert creates one patient, not two (#954).
- **SDI (Italy):** a scarto can be re-sent once; a second click no longer builds a second file for the same invoice (#955).
- **Staff tasks:** two people claiming the same task at once give it one owner and one status change (#956).
- **Reports:** productivity and visit-frequency count appointments on the clinic's days (#942).
- **Reports:** the budget report counts budgets on the clinic's days (#941).
- **Recalls:** the appointment auto-link matches recalls on the clinic's month, not the UTC one (#940).
- **Payments:** the patient's Pagos panel shows payments on their own date in clinics behind UTC, not the day before (#939).
- **Payments:** aging receivables buckets a patient by their oldest *unpaid* treatment, not their oldest treatment (#938).
- **Reports:** the appointment lifecycle analytics select the period on the clinic's days (#933).
- **Reports:** the scheduling report counts appointments on the clinic's days and weekdays (#932).
- **Notifications:** the "budget accepted" message dates the acceptance on the clinic's day (#922).
- **Schedules:** the copilot's free-slot search no longer offers booked evening slots on its last day (#921).
- **Activity journal:** the date filter uses the clinic's day (#920).
- **Reports:** the billing summary's paid-in-period total uses the clinic's days (#919).
- **Budget:** the list's date filter uses the clinic's day, not the UTC day (#918).
- **Treatments:** deleting a performed treatment, or setting it back to planned, no longer leaves its price owed in the patient's ledger and pending charges (#896).
- **Treatment plans:** completing the last session works again when the item's treatment was already marked performed on the odontogram. This regressed in #893 (#897).
- **Treatments:** a sessioned treatment no longer books more revenue than its price. Marking it performed on the odontogram after one of its sessions was completed counted that session twice, and performing an already-performed treatment again booked the full price a second time. A treatment that is already performed now returns 409 (#891).
- **Purchase orders:** a receipt is only found under its own order's URL (#892).
- **Odontogram / periodontogram:** the history timelines date entries on the clinic's day instead of the UTC day (#910).
- **Payments:** refunds and earned revenue in the payment reports fall on the clinic's day, not the UTC day (#909).
- **Notifications:** appointment confirmations, cancellations and reminders show the appointment time in the clinic's timezone instead of UTC (#907).

## [2.11.0] - 2026-11-16

A hardening release. Many endpoints now check that the ids they receive
belong to the clinic, a set of race conditions is closed (invite links, RVG
approvals, patient links), and approving a queued agent action now runs it.
Also new: a CSV patient import screen and batch approve for the RVG queue.
Thanks @ZoliQua, @lamanji, @ahmadalzaro1 and @JLFinance25.

### Upgrade notes

- **API clients of the agent approval queue:** `POST
  /api/v1/agents/approvals/{id}/approve` now runs the action and answers
  `executed` or `failed` (plus `error`) instead of `approved`. `GET
  /api/v1/agents/approvals?status=` accepts only `pending`, `approved`,
  `rejected`, `executed` or `failed`; anything else answers 422 instead of
  an empty list.

### Added

- **Import patients from CSV in the app (#819).** The patient list has an
  *Import CSV* button. The new screen checks the file, lists rows with
  errors and possible duplicates, and imports after you confirm. Until now
  the CSV import was reachable only through the API.
- **Batch approve in the RVG queue (#844).** A sensor session drops many
  captures at once. They can now be approved in one go, with the same checks
  as a single approval. Thanks @lamanji.

### Fixed

- **Appointment duration from the catalog.** Picking treatments in the
  appointment modal set 30 min per treatment that had a price. It now sums
  the catalog's `default_duration_minutes` (#859).
- **The migration import dropped free-text notes (#872).** An unfinished
  note dated before a finished one was discarded as its "planned twin"; a
  vTiger test import lost 195 notes this way (#873).
- **The CSV patient import missed re-cased duplicates (#836).** A different
  case in the email or the DNI letter created the patient twice (#837).
- **S3 downloads blocked the server (#834).** The object body was read on
  the event loop, so a large file stalled every other request (#835).
- **Generated documents clipped the issuer (#822).** The patient metadata
  row now wraps within the page. Thanks @ahmadalzaro1.
- **Treatment consumables screen said stock is never deducted (#821).** It
  can be when a linked treatment is performed. The text and docs are fixed,
  and the links table fits on a phone. Thanks @ahmadalzaro1.
- **RVG scans with a failed file showed a green summary (#831),** and the
  patient pickers in the imaging viewer and AI queue searched on every
  keystroke (#831, #832). Thanks @lamanji.
- **Contextual help now covers the periodontogram sub-tab.** The help
  drawer requested a fragment the docs portal published under a name no
  app route can produce (`patients_{id}.html` vs `patients_id.html`), so
  the periodontogram tab never reached its documentation: the drawer
  loaded the patient-detail help from the top, the periodontogram
  section nowhere in view. A named diagnosis sub-view
  (`clinicalMode=diagnosis` + `diagnosisView=<view>`) now opens the
  parent patient-detail fragment at a `#<view>` anchor; the diagnosis
  container writes `clinicalMode` when a sub-tab is picked, so the
  anchor also fires entering through the default mode rather than only
  on deep links. The periodontogram documentation moved into the
  patient-detail page (en/es) as that anchored section; the standalone
  `periodontogram-view.md` screen docs are gone (#573).
- **Docs:** `PUBLIC_URL`'s port must match the Caddy container port (#858).
- **Linking two patients twice at the same time stored the pair twice or
  returned a 500 (#870).** The second request now gets the usual 409.
- **A treatment's sessions could be changed after the patient accepted the
  quote (#867),** so payments booked a different total. Editing, adding or
  deleting a session on a locked plan is now a 409. Adding a manual session
  was also always a 500 (#868).
- **A GDPR data-subject request could link another clinic's patient (#865).**
  An unknown patient was a 500. Both now return 404, as consents and erasure
  already did.
- **A staff task could be assigned to another clinic's user (#863).** The
  board then showed that person's name. An unknown assignee was a 500. Both
  are now a 400.
- **A catalog item could take another clinic's VAT type (#861).** Budget lines
  made from it then quoted that clinic's rate. An unknown VAT type, or an
  unknown category parent, was a 500. A category could be its own parent.
  Each case is now a 400.
- **A new treatment plan accepted any professional (#856).** Creating a plan
  did not check the assigned professional, unlike editing it: an unknown id
  was a 500, and another clinic's dentist was stored and then blocked every
  item added to the plan. Now 400.
- **An invoice line could get 0 % VAT from a foreign VAT type (#854).** The
  invoice endpoints accepted another clinic's series, VAT type and catalog
  item ids; a foreign VAT type was stored with a 0 % rate, and an unknown id
  was a 500. They now answer 400.
- **Another patient's visit could close a recall (#852).** A recall could be
  linked to any appointment id, including another patient's or a
  nonexistent one (a 500), and completing that other patient's visit marked
  this patient's recall done. The assigned professional was not checked
  either. Both now have to belong to the clinic and, for the appointment, to
  the patient.
- **One RVG file could be approved twice (#850).** Two approvals of the same
  queued file at once could file the X-ray under two patients, and an
  approval that started during a reject still went through. The second
  decision now waits and gets "already decided".
- **An invitation or password-reset link could be used twice (#846).** Two
  requests carrying the same link at the same moment both set a password and
  both got a session, and the last password written won. The account row is
  now locked while the link is checked, so the second request gets "Invalid
  or used link".
- **Staff accounts after a migration import (#848).** The import created a
  second, disabled account when the existing one was stored with capitals
  (`Anna.Kovacs@…`), and that person could then no longer log in typing
  their address in lowercase. Logging into any imported account before an
  admin sent a reset link answered 500 instead of "Invalid email or
  password". Both are fixed.
- **A clinic could lose its last admin (#842).** A user whose custom role
  grants `admin.users.write` could not demote the last admin, but could
  deactivate them or remove them from the clinic, and the demotion check
  counted deactivated admins as remaining. All three now refuse with 400 unless
  another active admin remains.
- **Staff email addresses were case-sensitive (#840).** A user created as
  `Anna.Kovacs@…` got "Invalid email or password" when logging in as
  `anna.kovacs@…`, and the same mailbox could be registered twice under a
  different case. New and changed addresses are now stored lowercased (as the
  migration import already did), and login and the duplicate checks ignore
  case, so existing mixed-case accounts keep working.
- **A login before the page finished loading put the password in the URL (#838).**
  The login form had no `method`, so until JavaScript took over a click on
  **Login** submitted it natively as GET, and the email and password landed in
  the address bar, browser history and access logs. Every form with a password
  field now posts: login, invitation, first-run setup, new user, SMTP settings
  and the VeriFactu certificate upload. A frontend test fails on any new
  password form that doesn't.
- **Approving a queued agent action did nothing (#686).** Approval only
  recorded the decision, so an approved erasure erased nothing. Approving
  now runs the queued call with the reviewer's permissions (they need the
  tool's own permission as well as `agents.supervise`) and the stored
  arguments re-validated. The request ends `executed` or `failed`, and a
  failed run's error is returned by the approve endpoint. Approving
  twice, or two reviewers at once, runs it once. `approved` now means
  "decided but never finished" (the process stopped mid-run) and is not
  retried; list those with `GET /api/v1/agents/approvals?status=approved`.
- **Downloaded PDFs ended in `.pdf_` on Windows (#828).** Invoices, budgets
  and generated documents kept the closing quote of the server's
  `filename="….pdf"`, which Windows replaces with `_`. Thanks @j4py for
  the report.

## [2.10.0] - 2026-11-06

Module settings registry with billing as the pilot, S3-compatible storage
for media, and a round of fixes across notifications, patients, recalls,
agenda, copilot and the odontogram. Thanks @ZoliQua and @lamanji.

### Upgrade notes

- **Billing footer and bank details are capped at 2000 characters.** A
  longer value saved before this release reads as empty until it is
  re-entered (Settings > Billing > Preferences). See "Changed" below.
- **Stricter API validation (API clients only, the screens never sent
  these values):** an unknown notification type on `POST
  /api/v1/notifications/send` and the Kapso template map, an unknown
  allergy severity, and a patient `status` other than `active` /
  `archived` now answer 422 instead of being stored. Actions on a done or
  cancelled recall answer 409.
- **S3 media storage is opt-in.** Nothing changes unless you set
  `STORAGE_BACKEND=s3`. If you switch an existing install, copy the
  storage volume into the bucket first, keep the volume (generated PDFs
  and migration imports stay on it), and back the bucket up on the
  provider side: `dentalpin db backup` does not cover it and says so.

### Added

- **Module settings registry (ADR 0042, #755, thanks @lamanji).** Modules can declare simple
  clinic-scoped settings through `BaseModule.get_settings()`; the core
  validates them at discovery, stores values under
  `clinics.settings[<module>]` and serves them at
  `GET/PATCH /api/v1/settings/{module}` with per-setting read and write
  permissions. A generic `SettingsModuleForm` renders the declarations,
  PATCHes only the fields the user changed, sends no request on an
  unchanged save and blocks an emptied required integer with an inline
  message. Billing is the first module on it (Settings > Billing >
  Preferences), with its legacy settings endpoints delegating to the same
  service. The new
  strings are translated in de/fr/it/pt/pt-BR; ar/hi/hu/pl/ta/te fall
  back to English.
- **S3-compatible storage for media** (#806, thanks @lamanji). Uploads
  (documents, photos, X-rays and their thumbnails) can live on AWS S3,
  MinIO, Wasabi, Cloudflare R2 or Hetzner instead of the Docker volume,
  selected with `STORAGE_BACKEND=s3` and the `STORAGE_S3_BUCKET`,
  `STORAGE_S3_REGION`, `STORAGE_S3_ENDPOINT_URL`,
  `STORAGE_S3_ACCESS_KEY_ID` and `STORAGE_S3_SECRET_ACCESS_KEY` keys
  (forwarded in all deployment composes). A missing bucket fails at
  startup instead of on the first upload. No migration.

### Changed

- **Invoices pick up the clinic's configured defaults.** The
  new-invoice and budget-invoice screens pre-fill the payment term
  from `default_payment_term_days` (Settings > Billing >
  Preferences), and the invoice PDF prints the clinic's bank details
  and a custom footer text when those settings are filled in (#755).

- **Clinic settings stored with an invalid value now read as the default**
  (ADR 0042). A module that declares its settings through the core
  settings registry validates each stored value on read. A value that fails
  its declaration (wrong type, out of range, longer than `max_length`)
  falls back to the declared default and logs a warning naming the module
  and key, where the old hand-written endpoints returned it coerced or
  as-is. Billing is the first module on the registry: its footer and bank
  details are now capped at 2000 characters, so a longer value saved before
  the cap reads as empty until it is re-entered.

### Fixed

- **Turning a patient's email off also silenced WhatsApp and SMS.** The
  consent check still treated the email switch as an opt-out of every
  channel, so a patient who declined email but kept WhatsApp got no
  automatic appointment confirmation or cancellation, welcome, quote
  reminder or recall message. Each channel switch now
  blocks only its own channel, as the patient card already says (#789).
- **The odontogram History tab drew today's chart for every date.**
  Picking a date changed the list of changes but not the chart, so a date
  before a treatment still showed it. The chart now shows that date
  (#820).
- **Two unassigned appointments warned that they shared a cabinet** when
  dragged or resized over each other in the agenda. An appointment with
  no cabinet now shares none; the same-professional warning is
  unchanged (#800).
- **Done and cancelled recalls stay closed.** Snooze, cancel, complete
  and contact attempts on a closed recall are refused (409 on the API,
  an error from the copilot tools), a completed appointment no longer
  touches a recall someone already closed, and the recall row hides the
  actions (#805).
- **"Prefer not to say" showed as a raw translation key** on the
  patient's personal info card (#803).
- **A patient `status` sent by `PUT` skipped the archive and restore
  cascades.** Archiving that way left documents and imaging studies
  active, restoring left them archived, any string was stored, and
  `null` answered 500. It now goes through the same archive and restore
  path as the screens (#795).
- **An unknown allergy severity was stored without raising an alert**
  (e.g. `severe` or `High`). It now answers 422 on create, update and
  the medical-history bulk replace; stored rows still read (#794).
- **A misspelt notification type failed silently** on the manual send
  endpoint, the `send_notification` copilot tool and the Kapso template
  map. It now answers 422 (#790).
- **Copilot: a `null` monthly limit was ignored and a negative one was
  stored.** `null` now removes the limit and a negative value answers
  422 (#799).

## [2.9.0] - 2026-10-27

Hindi, four more LLM providers for the copilot, kiosk self check-in, and a
large correctness sweep (concurrency, tenant scoping, clinic-calendar dates,
422/409 instead of 500). Thanks @ZoliQua, @lamanji, @tresundios and
@abdd8433.

### Upgrade notes

- **Upgrade note (production):** `BUDGET_PUBLIC_SECRET_KEY` is now
  required. A production boot without it fails fast with an actionable
  message instead of signing public budget sessions with the staff-JWT
  `SECRET_KEY`. Blank, whitespace-only, and whitespace-padded values are
  also refused, so generate a clean value (e.g. `openssl rand -hex 32`)
  before upgrading; `docker-compose.prod.yml` and
  `docker-compose.coolify.yml` now both refuse to start without it.
- **Upgrade note (production):** `AGENDA_PUBLIC_SECRET_KEY` is now
  required on the same terms: a production boot without a clean value
  fails fast instead of signing QR check-in tokens with the staff-JWT
  `SECRET_KEY`. Set it alongside `BUDGET_PUBLIC_SECRET_KEY` (see the note above) before upgrading.
- **Heads-up (production email):** `EMAIL_PROVIDER=console` (the dev
  default) delivers nothing (#614). A production instance that never
  set `EMAIL_PROVIDER` boots normally but logs an ERROR when it first
  resolves the provider (on the first email, since resolution is lazy),
  writes metadata-only log lines (no bodies, no names), and reports
  sends as failed so the UI stops claiming delivery. Set
  `EMAIL_PROVIDER=smtp` with real credentials, or
  `EMAIL_ENABLED=false` if the instance sends no mail (sends are then
  skipped, not retried or reported as failed). The public demo is
  affected too: it runs production, so it now logs metadata and reports
  those sends as failed instead of printing the message and reporting it
  sent.

### Added

- **Copilot: Ollama LLM provider adapter** (self-hosted, local, no API
  key) over its OpenAI-compatible endpoint. `OLLAMA_SPEC` needs no key
  and reads its endpoint from a new `base_url_setting`
  (`OLLAMA_BASE_URL`, default `http://ollama:11434`); the factory threads
  it into `ProviderConfig`. Per-clinic selection; dev, prod and Coolify
  compose forward the setting, and an unreachable host raises an
  `LLMConfigError` naming `OLLAMA_BASE_URL` instead of the SDK's bare
  `Connection error.`. No bridge, settings or UI change (#332).
- **Copilot: OpenRouter + Groq LLM provider adapters** over their
  OpenAI-compatible endpoints (same subclass shape as Gemini;
  `OPENROUTER_API_KEY` / `GROQ_API_KEY` + per-clinic selection, specs
  registered from `on_activate`). No bridge, settings or UI change (#332).
- **Copilot: Gemini LLM provider adapter** over Google's OpenAI-compatible
  endpoint (same wire format and `openai` tool dialect as the OpenAI
  provider; `GEMINI_API_KEY` + per-clinic selection, spec registered from
  `on_activate`). No bridge, settings or UI change (#332).
- **Hindi (`hi`, हिन्दी) locale** — core app and every module layer,
  patient email templates, PDF labels (`hi_IN` money/date formatting,
  Devanagari via Noto Sans Devanagari), and a Hindi demo seed
  (`--lang hi`): an India GST clinic in New Delhi (GST state 07,
  GSTIN `07ABCDE1234F1Z2`) with Hindi patient names. `README.hi.md` added.
  Country-specific compliance modules (`verifactu`, `nav_online`,
  `sdi_it`, `sistema_ts`) and the Verifactu emails are not translated
  to Hindi; they fall back to English.
- **Kiosk self check-in, phase 1** (#480, ADR 0037). A patient checks in
  from the QR link in their reminder: the token records its source, the
  reminder carries the link, and check-in only opens within a window
  around the appointment's start time (#667, thanks @lamanji).

### Changed

- **Upgrade note (production):** `AGENDA_PUBLIC_SECRET_KEY` is now
  required on the same terms: a production boot without a clean value
  fails fast instead of signing QR check-in tokens with the staff-JWT
  `SECRET_KEY`. Set it alongside `BUDGET_PUBLIC_SECRET_KEY` (see its
  note below) before upgrading.
- Email templates missing in a locale now fall back to the English
  template instead of rendering nothing.
- **GDPR erasure now pulls a contributor registry, not a fan-out** (#546,
  ADR 0038). `gdpr` calls every registered erasure contributor
  (`notifications`, `recalls`) inside the erasure transaction and builds
  the per-scope coverage list (`ErasureCoverage`) from their answers — a
  scope with no contributor produces no row. `gdpr.erasure.executed` is a
  post-commit announcement. Fiscal, signature and clinical records stay
  retained (Art. 17(3)), hardcoded as interim rows until their
  contributors land. `ErasureResult.coverage_note` is removed in favor of
  the `coverage` list (no frontend reader affected).

### Security

- **A consent could be recorded against another clinic's patient.**
  `ConsentService.grant_or_withdraw` built the row straight from the
  payload id with no patient lookup, so any tenant got a 201 against any
  patient id — and an unknown id surfaced as a `ForeignKeyViolation`,
  i.e. a 500 for what is a bad request, with the 201/500 split acting as
  a cross-tenant patient-existence oracle (#562). Both paths now do a
  clinic-scoped patient lookup first: unknown or foreign ids answer 404
  on HTTP and `{"error": "patient not found"}` on the agent tool, before
  anything is written.
- **A budget could be assigned a professional from another clinic.**
  `assigned_professional_id` was a plain FK to `users` with no
  membership check, so a caller naming a user id from a different clinic
  had it stored — and the budget then rendered that user's name back. An
  unknown id surfaced as a `ForeignKeyViolation`, i.e. a 500 for what is
  a bad request. Both paths now answer 400, on create and on update. The
  patient on the same route was already checked against the clinic; the
  professional was not.
- **The backend no longer trusts `X-Forwarded-For` from any peer** (#623).
  `backend/Dockerfile` and every compose file ran uvicorn with
  `--forwarded-allow-ips *`; with `*` uvicorn takes the **leftmost**
  `X-Forwarded-For` entry, which the client writes. The login rate limit
  keys on `request.client.host` (`get_remote_address`), so a client
  sending a fresh header per attempt got a fresh bucket per attempt and
  the limit stopped existing — and the same value is stored as the
  session's `client_ip`, so the audit trail could be forged with it.
  The flag is gone; uvicorn now reads `FORWARDED_ALLOW_IPS`, which every
  compose file sets to loopback plus Docker's address pools and which
  deployments override for their own proxy chain
  (`.env.example`, `docs/user-manual/{en,es}/operations.md` §1).
  Restricted, uvicorn walks the header right-to-left and stops at the
  first hop outside the list, so the real client is used whether the
  proxy overwrites the header or appends to it — the append case is
  spoofable under `*` even behind a proxy. `_client_ip()` no longer
  re-parses the header, and the backend logs the effective value at
  startup (error in production if it is still `*`).
- **Coolify: trust Traefik's 10.0.x networks** (follow-up to #623).
  `docker-compose.coolify.yml` now defaults `FORWARDED_ALLOW_IPS` to also
  include `10.0.0.0/8`. Coolify creates its Docker networks there, so the
  previous default made every client resolve to Traefik's IP and turned
  the login rate limit global.
- **`allowed_tools` is now enforced, not just declared** (#558).
  `BaseAgent.allowed_tools` existed with zero enforcement references
  anywhere in `app/`, while `docs/technical/creating-modules.md` told
  module authors it was "a hard list — the agent cannot invoke anything
  outside it". `ToolRegistry.call` now checks it as step 2 of its
  enforcement order (before guardrails, so a call the agent was never
  allowed to make cannot consume its rate limit or open an approval
  request) and audits the refusal as `BLOCKED`. The list reaches the
  chokepoint through the new `AgentContext.allowed_tools`, where `None`
  means "no subsetting" — what copilot and other conversational
  surfaces use, so their behaviour is unchanged — and an empty list
  permits nothing, which is `BaseAgent`'s default.
- **Tenant scoping closed in four more places:** the recall suggestion
  patient lookup (#727), `patients_clinical` list helpers, 1:1 getters and
  bulk archive (#728), and the notification handlers' row reads (#729)
  now filter by clinic (thanks @lamanji).
- **Public budget page: per-IP lockout, production-only signing secret,
  audited accept/reject** (#636), and a minimized pre-verification
  payload (#647) (thanks @lamanji).
- **Copilot redaction closes its key gaps** and tokenizes known values
  wherever they appear in a tool result (#688).

### Fixed

- **A patient's opt-out from appointment reminders was ignored** (#683).
  Reminders, and staff sends of quotes and invoices, are forced sends, and
  the per-type opt-out was only checked for unforced ones. It now blocks
  every send, and the patient card has a switch per message type, so the
  opt-out can be recorded without calling the API by hand.
- **"Load default catalog" failed for a clinic with its own VAT type at a
  preset rate.** A second 0% type next to the seeded exempt one made
  `POST /catalog/seed` answer 500; the seed now reuses the system type.
- **A per-type notification opt-out with a misspelt key was stored and
  ignored** (#683). The keys are now a closed list, so an unknown one is a
  422; saving one opt-out keeps the patient's other recorded choices; and
  `recall_reminder`, `budget_reminder` and `invoice_sent` are part of the
  default record.
- **The recalls dashboard counted a different month on each host** (#684).
  `completed_this_month` and `conversion_rate` bounded the month with naive
  datetimes, which the driver reads in the app process's zone, so the same
  data answered 1 on a UTC container and 3 on a Europe/Madrid one. The month
  is now the clinic's (`Clinic.timezone`), on every host. The new
  `clinic_zone` / `clinic_zone_for` helpers in `app/core/utils/dates.py`
  return the clinic's zone for bounds like these.
- **The first invoice of a new year could not be issued** (#689). A
  series with `reset_yearly` (the default) restarts at 1 every January,
  but the fiscal backstop index made the sequential unique over the
  series' whole life, so on 1 January issuing answered 500. Invoices now
  store their `fiscal_year` and the sequential is unique per series and
  year (migration `bil_0006`).
- **Dates showed one day early in the Americas.** `new Date('2026-10-20')`
  is UTC midnight per spec, so in any zone behind UTC every date-only field
  (invoice and due dates, quote validity, payment dates, dates of birth, a
  recall's due month) rendered as the previous day — a November recall
  read as October in Mexico City. The host now exports `parseDateOnly`
  (`frontend/app/utils/wallClock.ts`, promoted from the payments report),
  and the date formatters in 13 modules go through it.
- **Two backend vocabularies reached the UI with no label** (#695). The
  patient file's appointment list rendered `appointments.checked_in` /
  `appointments.in_treatment` in the status badge, because it read a stale
  flat `appointments.<status>` namespace instead of the canonical
  `appointments.status.*`; the duplicate is deleted and the component now
  calls `useAppointmentStatus().statusLabel`. And `invoice.payments.methods`
  was missing `upi` / `netbanking` (#365) in all 12 host locales, so
  invoices, the financial by-method report and the dashboard tile labelled
  India's payment methods with their raw value — the labels the payments
  layer already ships were copied in. A new guard,
  `backend/tests/test_i18n_vocabulary_labels.py`, pins 20 (i18n namespace →
  closed backend vocabulary) pairs: neither locale parity (a key missing
  everywhere keeps parity) nor the literal-key resolver (#631, dynamic keys
  are out of its scope) can see this class.
- **The AI copilot could never be configured on the Coolify stack.**
  `docker-compose.coolify.yml` forwarded no LLM key at all — not
  `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`,
  `OPENROUTER_API_KEY` or `GROQ_API_KEY` — while
  `docker-compose.prod.yml` forwarded them. Neither file uses
  `env_file`, `CopilotSettings` stores provider and model but no key, and
  `copilot/bridge.py` resolves the key from deployment settings alone, so
  on Coolify every copilot request raised `LLMConfigError` regardless of
  what the operator set. Every provider key plus
  `COPILOT_PROVIDER_DEFAULT` is now forwarded, `.env.prod.example`
  names them, and a guard (`backend/tests/test_copilot_compose_wiring.py`)
  reads the keys off the registered provider specs so a new provider
  fails until both stacks forward it.
- **26 UI strings showed the i18n key instead of a message** (#631).
  `errors.loadFailed`, `errors.createFailed`, `errors.updateFailed` and
  `errors.deleteFailed` existed in no locale file, so a clinic saw a toast
  titled `errors.updateFailed`; `treatment_plan` alone had 21 of the sites.
  The four keys are now in all 12 host locales, `common.more` became the
  interpolated `common.andMore` (`+{count} more`), and the one `common.view`
  tooltip reuses the existing `common.viewDetails`. A new guard,
  `frontend/tests/i18n/key-resolution.test.ts`, resolves every literal
  `t('…')` key against the merged English set — the locale-parity test
  cannot see this class, because a key absent from *every* locale keeps
  parity perfectly.
- **Ten UI strings rendered one hardcoded language to every locale**
  (#697). `actions.change`, `common.optional`, `common.expand`,
  `common.collapse`, `clinical.diagnosis.openNotes`,
  `attachments.linkError`, `documents.viewError` and the three
  `photoGallery.*` upload/fetch messages existed in no locale file, so the
  default message passed at the call site is what rendered: an English
  clinic read "Cambiar" / "Opcional" / "Expandir" on the media upload
  controls and the patient alerts banner (two of them aria-labels), a
  Spanish one read "Error loading photos" in a toast. All ten are now in
  the 12 host locales, phrased from the strings each locale already uses
  for the same kind of message, and the redundant defaults are gone from
  the call sites. `key-resolution.test.ts` no longer skips a call that
  passes a default message — the default may stay, the key has to exist —
  which is the follow-up its own docstring asked for.
- **GDPR retention policies can no longer disagree with each other**
  (#562). Two active policies for one (clinic, category) made erasure
  eligibility pick one at random (unordered dict collapse). Creating a
  policy now supersedes its active predecessors in the same transaction
  (rows stay as history, and reactivation is not a path); a partial
  unique index (`gdpr_0002`, which first reconciles pre-existing
  duplicates) backstops concurrent creates, answered 409.
- **The breach register no longer accepts illegal transitions or forged
  stamps** (#562). `DataBreachService.update` took any status in any
  order (a `reported` breach could return to `under_review` keeping a
  stale reported latch) and any explicit `notified_authority_at`.
  Transitions now follow a fixed table (illegal moves answer 422) and
  the authority timestamp is stamped only by the `reported` transition.
  An Art. 33 entry with zero data categories is rejected at the schema.
- **An admin editing another user's clinical note always returned 500.**
  `NoteService.update` fetched the note without eager-loading `author`,
  and `ClinicalNoteResponse` declares that field, so building the
  response lazy-loaded the relationship inside an async session and
  raised `MissingGreenlet`. Editing your *own* note worked, because the
  author is the caller and already in the session's identity map — so
  the only broken path was the documented admin override, and it had no
  test. Found by exercising every mutating endpoint against a seeded
  database.
- **The split-host cookie warning told PaaS operators to set a value
  browsers reject** (#444). `_shared_parent` built `.onrender.com` from
  `app.onrender.com` + `api.onrender.com` — two labels, so it passed the
  existing "a public suffix is not a parent" check — and the guard then
  advised `COOKIE_DOMAIN=.onrender.com`, which the browser drops. The
  operator restarted the backend and nothing changed. Known hosting
  suffixes now resolve to no parent, and the remedy for that case points
  at `NUXT_API_PROXY=true` (shipped in 2.8.0 for exactly this shape)
  instead of suggesting they go and buy a domain. A real multi-label
  domain such as `.example.co.uk` is still suggested as before.
- **The help-portal build now fails on a fragment slug collision** and
  warns about a slug the app can never request (#573, partial). Two
  screens whose routes collapse to the same slug used to write the same
  `.html`, last one winning, with nothing to show it had happened — and
  the obvious fix for the periodontogram route (`{id}` → `[id]`) walks
  straight into that: it would have silently taken the patient-detail
  page's help away. The underlying question of how a query-selected
  sub-view gets its own fragment is still open on #573; this only makes
  the two failure modes visible.
- **Concurrent writes run once.** Budget numbers (#773), budget, agenda,
  treatment plan, payroll and prescription transitions (#775-#778) and
  every `SELECT … FOR UPDATE` (#771) now take a row lock that re-reads the
  row, so two clicks at the same instant no longer double a transition.
- **Dates follow the clinic's calendar, not the server's.** Invoice
  dates (#719), every server-side "today" (#720, #780), PDF timestamps
  (#706) and the agenda's patient summary (#739).
- **Clearing a field clears it.** Emptying an optional input used to
  answer 422 or silently keep the old value in patients_clinical,
  catalog, budget, agenda, media, billing, sdi_it, nav_online,
  sistema_ts, inventory, orthodontics and india_gst (#741-#749, #757,
  #767).
- **Deletes that hit a reference answer 409, not 500** (cabinets,
  webhook subscriptions, plan items, inventory items, linked orthodontic
  cases, invoice-series prefixes; #661, #751-#758), and a value wider than
  its column answers 422 (#702, #764).
- **Billing and reports:** an invoice cannot be credited past its total
  (#772); receivables are net of refunds again (#691); Verifactu rounds
  fiscal amounts like the invoice row (#692) and its ledger filters work
  (#725); a deleted treatment frees its internal code (#737); only an
  unlinked draft quote can be deleted (#760); a quote resend takes the
  next free version (#663).
- **The treatment-plan auto-close cron never ran** (#628): it queried a
  column that does not exist and failed silently every night.
- **Nuxt UI v4 leftovers:** pagination (#730) and dismissible alerts
  (#732) bind the v4 API; the odontogram diagnosis plan selector uses v4
  items (#726); the odontogram loads every page of treatments (#717).
- **The frontend called paths the backend does not mount** (#700); a new
  test checks every API path against the OpenAPI schema (#710).
- **Copilot tools:** `get_budget` crashed on any budget with a line item
  (#675); id parameters are typed as UUID and closed vocabularies as
  `Literal`, so the chokepoint rejects a bad value by name (#678, #682);
  `COPILOT_MAX_TOKENS` reaches the bridge (#673).
- Razorpay shows the real payment method (#653, thanks @abdd8433);
  prescriptions show a country-aware license caption (#668).

### Tests

- **Every declared scheduled job is now executed by a test** (#629).
  `test_scheduler_jobs.py` asserted the job *ids* and never called them,
  which is how the 03:00 auto-close cron shipped querying a column that
  does not exist and failed silently every night for months (#628).
  `test_scheduled_jobs_run.py` resolves all 17 declared jobs and runs
  each against a real (empty) schema — a schema-and-import smoke test,
  not behaviour coverage, which is what keeps it at ~12s. Confirmed it
  catches #628's regression when the old query is put back.
- **Four tests read the local clock while the code under test uses UTC**,
  so they pass in CI (UTC) and fail east of UTC for part of every day —
  `test_budget_expired_detail_410`, `test_strip_excludes_appointments_on_other_days`,
  `test_get_odontogram_at_date_returns_empty_state` and
  `test_opposition_roundtrip`. Each now uses `datetime.now(UTC).date()`,
  matching the route it asserts against. No product code changed.
  A new `backend-test-east-of-utc` CI job runs the clock-reading tests
  under `TZ=Pacific/Kiritimati` (UTC+14), selecting the files at run time
  so a new test of this shape is covered the day it lands.
- **A typo in a route's permission string now fails CI.** The tool
  registry already guarded this (`test_every_tool_permission_exists`,
  "would otherwise silently always-deny"); routes gate on the same
  strings with no equivalent check, and the consequence is worse — a 403
  for every user, forever, with nothing logged to say the string was the
  problem. The tree is clean today (673 literal call sites, 189 distinct,
  all valid), so `test_route_permissions.py` is purely preventive.
- Migrations are checked against the schema the models declare (#704); a
  slot nobody renders fails CI (#694); six removable modules get
  branch-scoped uninstall round-trips (#646, thanks @lamanji).

## [2.8.0] - 2026-10-07

### Added

- **Same-origin API proxy for split-domain PaaS hosts** (`NUXT_API_PROXY=true`):
  the frontend forwards `/api/v1/**` to `NUXT_API_BASE_URL_SERVER`, so
  deploys on public-suffix hosts (`*.onrender.com`, `*.vercel.app`…) keep
  host-only session cookies without a custom domain. Off by default (#624). Setup in
  `docs/user-manual/{en,es}/operations.md` §1.
- **Telugu (`te`, తెలుగు) locale** (#589 via #617, thanks @tresundios) — core app and every module layer,
  patient email templates (HTML + TXT), PDF labels, and a Telugu demo
  seed (`--lang te`): an India GST clinic in Hyderabad, Telangana
  (state 36) with traditional Telugu patient names. `README.te.md` added.
- **Brazilian Portuguese (`pt-BR`) as a host-only overlay on `pt`** (#509, #521, thanks @dupotey):
  small delta locale file, `fallbackLocale` chain `pt-BR → pt → en`, Nuxt UI
  `pt_br`, communications language + Brazil country preset, PDF Babel `pt_BR`,
  labels reused from `pt`, email templates falling back `pt-BR → pt`.
  Only templates with vocabulary deltas live under `backend/templates/email/pt-BR/`).
- **Orthodontics: installments via plan links** (#578, #270, thanks @lamanji) —
  link a case to a treatment plan item, generate a down payment + monthly
  schedule that replaces the pending sessions (total validated), and collect
  each installment from payments.
- **`imaging_viewer`** — RVG queue tabs per status with live counts
  (#587) and the linked sensor identities list with an unlink action
  (#583), thanks @lamanji.
- **`leads`** — confirmation before rotating the intake key (#510, thanks
  @abdd8433).
- **CI** — `node-image-freshness` job keeps the Dockerfile Node major and
  the CI pins in step (#581, thanks @lamanji).

### Changed

- **Core migration `0009`: one membership per user per clinic** (#619,
  thanks @lamanji). Existing duplicate `clinic_memberships` rows are
  removed, keeping the most recently created one. If you ever had
  duplicates, check each affected user's role after upgrading.
- **Rate limiter on by default** outside test runs (`TESTING=true` opts
  out), `ENVIRONMENT` validated at boot, core migration spine pinned
  (#604, thanks @lamanji).
- **Email** — the production compose files forward every `EMAIL_*`
  setting, and the backend logs an error at startup when production runs
  the `console` provider (#615, #614, thanks @ZoliQua).
- **GDPR** — erasure results carry a `coverage_note` stating that only
  patient-row identity fields are erased (#621, #546, thanks @lamanji).

### Fixed

- **Security** — clinic-scoped clinical getters, sanitized download
  filenames and repaired copilot guardrails (#596); public budget `/meta`
  lookup scoped to the budget's clinic (#592); `/health/ready` no longer
  leaks database error text (#606, thanks @pollychen-lab); CSV exports
  neutralize spreadsheet formulas everywhere (#613, #611, thanks
  @ZoliQua); self-demotion and last-admin demotion refused, user list
  gated on read (#600).
- **Copilot** — redaction tokens salted per conversation (#601);
  re-confirming an approved write replays the stored result instead of
  re-running the tool, and turns have an iteration bound (#603).
- **Memberships** — duplicate rows no longer 500 membership checks (#598,
  #599, thanks @lamanji and @Kshot3000).
- **Module restart** never kills an unsupervised backend (#602).
- **Reports** — soft-deleted plans no longer counted in the pipeline
  (#612, #610, thanks @ZoliQua).
- **`imaging_viewer`** — approving an import whose file vanished marks it
  as failed instead of leaving it stuck pending (#582).
- **`leads`** — intake key "last used" in the UI locale (#575); dead
  availability field and unused keys removed (#618, thanks @abdd8433).
- **Infra** — pip seeded into the backend venv; empty module layers fail
  loudly (#595).

### Docs & tests

- Six permission tables filled and migration docstrings corrected
  (#597); `COOKIE_DOMAIN` cannot be a public suffix (#609); uninstall
  round-trip tests resolve their downgrade targets (#605).

## [2.7.1] - 2026-10-02

### Fixed

- **Login on plain-HTTP installs** — since 2.7.0 the session cookies
  were always `Secure` in production, which browsers drop over
  `http://` on anything but localhost: a LAN install at
  `http://192.168.x.x` logged in and bounced straight back to `/login`.
  `Secure` now follows the scheme the browser used
  (`X-Forwarded-Proto`, else `Origin`); HTTPS deployments are unchanged
  (#594).
- **Copilot** — `date_of_birth` is redacted before it reaches the LLM
  provider (#585, #534, thanks @readyagentsdev).
- **Dev environment** — the frontend container heals a stale
  `node_modules` anonymous volume on start (#588, thanks @lamanji).

### Changed

- **`imaging_viewer`** — RVG folder scans report their counts in a
  summary toast (#580, thanks @lamanji).

### Tests

- Public-route audit with adversarial tenant-scoping pins (#579, thanks
  @lamanji) and a lint that forbids UTC day-slicing in the UI (#576,
  #522, thanks @ZoliQua).

## [2.7.0] - 2026-09-30

### Added

- **Twelve new optional modules** (all manual-install from the admin UI):
  - **`sdi_it`** — Italian FatturaPA/SDI e-invoicing: FPR12 builder,
    B2B gate, PEC transport with IMAP receipt polling, settings and
    records pages and an invoice SDI panel (#410, #418, #435, #436,
    #133, thanks @ZoliQua).
  - **`sistema_ts`** — Sistema Tessera Sanitaria submission of paid
    patient invoices, patient opposition and per-item `tipoSpesa`
    (#437, #442, #134, thanks @ZoliQua).
  - **`payment_gateways`** + **`razorpay`** — a provider-neutral
    gateway contract with Razorpay as the first adapter; test/live mode
    derived from the key prefix (#439, #445, #474, #481, #518, #263,
    thanks @tresundios and @ZoliQua).
  - **`sms_gateway`** — SMS delivery through pluggable providers for
    the notifications SMS channel (#392, #231, thanks @lamanji).
  - **`leads`** — inbound lead capture and pipeline (#476, #568,
    thanks @Valeriooooh and @abdd8433).
  - **`prescriptions`** — clinical prescriptions with compliance hooks
    and a localized PDF (#465, #490, #269, thanks @lamanji).
  - **`imaging_viewer`** — in-app DICOM study viewer (OHIF embed) on
    media documents (#503, #569, thanks @lamanji).
  - **`imaging_ai`** — on-demand AI segmentation jobs over imaging
    studies behind a Runner protocol (#504, #570, thanks @lamanji).
  - **`orthodontics`** — case tracking with monthly controls, slice A
    (#505, #270, thanks @lamanji).
  - **`treasury`** — cash and bank accounts with transfers and
    memo-gated corrections (#463, #491, #502, thanks @lamanji).
  - **`staff_attendance`** — clock in/out, current state and a daily
    report (#462, #492, #501, thanks @lamanji).
  - **`patient_segments`** — clinic-local patient tags for grouping
    and campaigns (#461, thanks @lamanji).
- **HttpOnly cookie sessions** with rotating, reuse-detecting refresh
  tokens and CSRF protection (ADR 0023), a warning when a split-host
  deploy can never receive the cookies, and session refresh for blob
  downloads, media streams and copilot (#394, #449, #451, #457, #353,
  thanks @ZoliQua).
- **Reports**: financial (aging buckets, issued trend, CSV),
  patient-stats and operational families (#385, #434, #230, thanks
  @lamanji).
- **Agenda QR check-in** with signed short-lived tokens and a public
  page, from the appointment quick-actions menu; ADR 0037 sets the
  kiosk self check-in design (#464, #493, #512, thanks @lamanji).
- **Notifications: built-in WebPush channel** with VAPID (#430, #63,
  thanks @lamanji).
- **Sidebar super-sections + Settings super-groups** (#232): module nav
  items self-place under `clinical`, `lab`, `financials`, `inventory`
  and `practice`; the Settings rail groups its categories into five
  labelled super-groups and every settings page gets one back control.
  Presentation only; copilot's standalone sidebar entry is removed
  (#429, #467, #488, thanks @lamanji and @ZoliQua).
- **Settings → Modules**: upgrade/installable signals, text search,
  per-state filter and pagination synced to the URL (#427, #447, #47,
  thanks @lamanji and @BabuBahir).
- **Auth RBAC step 4** (#46): `role_id` writes on membership/user
  endpoints with flag-aware callers; ADR 0029 (#415, #438, thanks
  @lamanji).
- **CSV import** with dry-run for patients and expenses, plus patient
  restore (#431, thanks @lamanji).
- **Ops**: `db backup` CLI and a disaster-recovery runbook (#432);
  opt-in backend error tracking via the Sentry protocol (GlitchTip
  compatible), DSN-gated and PII-free, with tracing as a separate
  opt-in (#466, #498, thanks @lamanji).
- **Copilot**: LLM provider registry (#456, #332, thanks
  @Aryan-coder-student); WRITE-versus-DESTRUCTIVE tool dispatch rule
  codified (#516, thanks @lamanji).
- **Arabic**: email templates and `ar` as a clinic communication
  language with RTL email layout (#508, from #426 by Haider Habeeb,
  @dev-7aider); Arabic for the remaining layers and extracted plural
  rules (#414, #428, #389, thanks @lamanji).
- Backend startup names `.env` keys that are not app settings instead
  of dropping them silently, and tolerates non-app keys (#513, #517,
  thanks @lamanji and @ZoliQua).
- **ADRs** on country billing positions: Portugal 0027 and France 0028
  (#408, #409, #412), Germany (#443), Poland and Brazil (#453), United
  States (#454) and Mexico (#455) (thanks @ZoliQua); 0038 subject export
  registry for GDPR (#574, #475, thanks @lamanji).
- `MAINTAINERS.md` with the review bar and merge criteria (#416) and
  strategy docs (#433, thanks @lamanji).

### Changed

- **License**: Licensor set to Dentared Odontology Services S.L. (#417, #419).
- **Payments**: recording a payment is split from collecting one
  through a gateway (#519, #506, thanks @ZoliQua).
- **Odontogram**: realistic occlusal view and crown profile without
  root (#364, #48, thanks @Mr-Neutr0n).
- Frontend Node engines pinned and LF endings enforced for shell/YAML
  (#478, thanks @lamanji).

### Fixed

- **PDFs render in every UI locale**: invoices (#423, #484, #422),
  budgets, purchase orders and prescriptions (#450, #487, #441, #485)
  and managed documents (#525, #524) (thanks @ZoliQua and @lamanji).
- Hydration mismatches in the settings rail and client-registered slots
  (#425, #458, #424, thanks @ZoliQua).
- Date pickers send the local calendar day, not its UTC rendering
  (#523, #522, thanks @ZoliQua).
- List filters: a cleared filter stays cleared and the Archived filter
  lists archived patients alone (#479, #520, #473, thanks @ZoliQua).
- Odontogram plan dropdown rebuilt on the supported items API (#471,
  #459, thanks @ZoliQua).
- Notifications read treatment names from a single
  `budget_treatments_context` (#528, #527, thanks @ZoliQua).
- Copilot publishes the data-bus namespace after a confirmed write
  (#577).
- Alembic: Windows-safe `version_locations`, guards for leftover dirs
  and for cross-module FKs without `depends_on` (#472, #477, #511,
  #572, #507, thanks @ZoliQua and @lamanji).
- Coolify compose passes the demo flag to backend and frontend (#529).
- Payroll draft delete actions, single error toast on procurement
  pages and documents clean-ups (#413, #496, #497, thanks @lamanji).
- `frontend/modules.json` restored to its canonical form (#584).

## [2.6.0] - 2026-09-07

### Added

- **Six new optional modules** (all manual-install from the admin UI):
  - **`purchase_orders`** — purchase orders with receiving, quality
    checks and PDF export (#369, thanks @lamanji), on top of
    **`supplier_items`** — per-vendor SKU and price links (#368,
    thanks @lamanji).
  - **`inventory_reorder`** — reorder suggestions from stock levels
    and draft PO generation (#377, thanks @lamanji) and
    **`supplier_ratings`** — delivery/quality metrics plus manual 1–5
    ratings (#378, thanks @lamanji). The whole supplier suite
    (roadmap #227) ships a shared five-page frontend layer with
    locales (#379, thanks @lamanji).
  - **`gdpr`** — EU 2016/679 compliance: data-subject requests with a
    30-day SLA, append-only consents, retention policies gating
    erasure, partial erasure with an immutable audit log, breach
    register and portability export (#374, #44, thanks @lamanji).
  - **`payroll`** — admin-only staff payroll with Fernet-encrypted
    bank/tax data, pay periods with a guarded status machine, entries,
    monthly reports and a frontend layer; empty draft periods and
    draft entries can be deleted (#383, #401, #399, #229, #391,
    thanks @lamanji).
  - **`nav_online`** — NAV Online Számla 3.0 real-time invoice
    reporting for Hungary, phase 1: the third `BillingComplianceHook`
    after `verifactu` and `india_gst`, with a queued worker and no
    network in the request path (#395, #341, thanks @ZoliQua).
- **Arabic (`ar`) interface with full RTL support** — core app at exact
  key parity plus every module layer, MSA register with Latin
  clinical/financial glosses, `html[dir]` driven from the active locale,
  Cairo Variable as the Arabic glyph carrier, FDI tooth charts pinned
  LTR, and phone/email/DNI tokens bidi-isolated so `+1 (212) 555-0007`
  no longer reverses (#375, #397, #398, #389, thanks @lamanji).
- **DB-backed, clinic-aware RBAC** (#46): `roles`, `permissions` and
  per-clinic override tables, a roles management API, a seeder and ADR
  0024; resolution stays code-based until `RBAC_FROM_DB` is switched on
  (#400, thanks @lamanji).
- **Notifications: SMS channel core** — `Channel.SMS` resolving to the
  patient's E.164 phone, opt-in preferences, preferred-channel ordering
  with SMS fallback and a per-clinic daily cap; transport arrives with
  the `sms_gateway` module (#384, #231, thanks @lamanji).
- **Payments: gateway prerequisites** — `upi`/`netbanking` methods
  gated on the clinic's server-side country, extension slots for
  gateway modules, an idempotency key on `record_payment` and a
  graceful winner-returns response on the concurrent same-key race
  (#370, #376, #365, thanks @ZoliQua).
- **Security**: Content-Security-Policy middleware with an inventory,
  Report-Only rollout and enforcement under e2e (#382, #355); a
  12-character password floor with ADR 0022 deferring TOTP MFA (#380,
  #354); and ADR 0023 for HttpOnly cookie sessions with rotating,
  revocable refresh tokens (#381, #353, thanks @ZoliQua).
- **ADRs for Italy**: 0025 SDI e-invoicing scope and transport for
  `sdi_it` (#402, #133) and 0026 Sistema Tessera Sanitaria submission
  for `sistema_ts` (#403, #134, thanks @ZoliQua).

### Changed

- **Production frontend builds ship one locale chunk per language**
  instead of one per layer: a local Nuxt module merges every layer's
  locale files at build time (593 → 335 client chunks, 8.1 → 7.6 MB);
  dev mode is untouched and `NUXT_I18N_CONSOLIDATE=0` opts out (#406,
  #322, thanks @ZoliQua).
- **Physical→logical CSS utilities across the core app and all module
  layers** for right-to-left readiness: directional spacing
  (`ml→ms`, `mr→me`, `pl→ps`, `pr→pe`), borders (`border-l/r→s/e`),
  text alignment (`text-left/right→start/end`), inset positioning
  (`left/right-*→start/end-*`) and the inline-style equivalents now
  resolve against the document direction. Identical pixels in LTR;
  mirrored under `dir="rtl"` (#397, thanks @lamanji).
- **Reproducible installs**: Python dependencies locked with `uv.lock`,
  frozen in the Docker image and drift-checked in CI (#371, #356);
  frontend CI runs `npm ci` so a drifted lockfile fails (#393, #388);
  frontend and docs-portal images move to `node:22-alpine` pinned by
  digest (#372, #367, thanks @ZoliQua).
- **CI guards the frontend prod-build memory budget** (6.8 GB RSS)
  and per-layer locale parity; the #322 "move host keys into layers"
  proposal was measured and parked (#330, thanks @ZoliQua).

### Fixed

- Discount-type and state-filter selects crashed on open because an
  item carried an empty-string value; five call sites now use `null`
  (#407).
- External-audit fixes: soft-delete in `patients_clinical`,
  `ajr_0001`/`mc_0001` migrations ordered after core `0001`, a one-time
  startup warning on the `SECRET_KEY` fallback, `ANTHROPIC_API_KEY`
  passed through the prod compose, plus locale and micro-fixes (#386,
  thanks @lamanji).

## [2.5.0] - 2026-09-02

### Added

- **Nine new optional modules** (all manual-install from the admin UI):
  - **`inventory`** — stock list with low-stock alerts (#277), then
    the core upgrade: unit cost tracking, stock movements with an
    audit trail and automatic deduction on completed treatments (#289,
    thanks @lamanji).
  - **`treatment_consumables`** — links catalog treatments to the
    inventory items they consume; feeds the auto-deduction above
    (#280, thanks @lamanji).
  - **`suppliers`** — supplier and procurement base module on top of
    `contacts`; backend-only foundation for the purchasing suite
    (#359, thanks @lamanji).
  - **`medication_catalog`** — clinic-wide medication list (#279,
    thanks @lamanji).
  - **`staff_tasks`** — staff handoff board (#267, thanks @lamanji).
  - **`activity_journal`** — append-only staff activity log with
    resolved actor names (#278, thanks @lamanji).
  - **`documents`** — branded PDF generation module
    (#319, thanks @lamanji).
  - **`whatsapp_webhook`** — WhatsApp via a signed webhook, the
    zero-onboarding adapter for any PBX/automation tool; HMAC signing
    and URL safety moved into `app/core/webhooks` so other adapters
    can share them (#347, #63, thanks @ZoliQua).
  - **`telephony`** — CTI gateway phase 1: HMAC-verified inbound call
    events, E.164 normalization, caller→patient matching, persistent
    call log and a screen-pop toast for ringing calls; the pop poll
    backs off to a 10-minute status probe on unconfigured clinics
    (#349, #366, #64, thanks @ZoliQua).
- **Integrations Phase 2** (#65): eight webhook triggers with a stable
  `event_id`, a token-authenticated public read API with `/public/ping`,
  `last_used_at` stamping on tokens and a structured patient find
  (#345, thanks @lamanji; #358).
- **Notifications: WhatsApp-first channel configuration** with a
  preferred channel per patient, manual send buttons on the patient
  summary and a `GET /notifications/channels` probe so the conversation
  card only renders where WhatsApp is actually available (#310, #287,
  #306, thanks @ZoliQua).
- **Copilot: Anthropic LLM provider adapter**, plus the design brief for
  pluggable free/local providers (#342, #340, #332, thanks @ZoliQua).
- **Polish (`pl`) and Italian (`it`) interfaces** — core app and all 20
  module layers; Polish ships CLDR-exact three-form plural rules (#285,
  #304, #144, #132, thanks @ZoliQua). **German and Hungarian** now cover
  every module layer too (#297, #335), and patient communications
  (email templates, reminders) render in de/hu/pl/it (#344). All nine
  core locales sit at 2489 keys, enforced by a new parity test (#302,
  #312, thanks @lamanji).
- **Flow-continuity batch** (#207): *Confirmar plan* links to its draft
  quote, *Programar cita* preselects the plan's pending treatments, the
  post-appointment dialog can close unmarked treatments and open the
  payment modal in place, and the signature modal prefills the signer
  (#306, thanks @ZoliQua).
- **Onboarding follow-ups** (#205): clinic address in `/setup`, "I see
  patients myself" as a first-class switch, guided mode opens the form
  directly, the guide bar counts the walk and the wizard language
  follows the country preset (#296, thanks @ZoliQua).
- **Agenda: export an appointment as `.ics`** (#282, #129).
- **India GST: GSTIN mod-36 checksum and state-code cross-check**
  (#295, #262).
- **E2E suite runs against a production build in CI** (#294, #259) and
  a country-readiness matrix is tracked in-repo (#339, #146).

### Changed

- **Module system hygiene**: the dependency-debt allowlists are drained
  to empty via provider inversion and seed relocation (#315, #309);
  `appointment_treatments` moved to `treatment_plan` (#338, #337); the
  four import-time registrations moved to `on_activate` with an
  AST-based ADR 0020 guard (#329); five missing module entry points
  declared with a regression guard (#328); Alembic branch-head
  resolution memoized to one walk per process (#336, #323); CI fails
  when a module migrations dir is not registered in `alembic.ini`
  (#346, thanks @lamanji).
- **Baked-but-uninstalled modules stop costing at runtime**: routes
  in `modules.json` plus a module-gate middleware (#333, #326).
- **useApi error contract**: unhandled 4xx responses surface the
  backend's message; silent-failure sweep across error states, input
  preservation and destructive confirms (#317, #311, #101).
- **Accessibility**: aria-labels on all 98 icon-only buttons across
  host and module layers, closing the sweep (#305, #307, #127).
- **Docs**: nine-language READMEs with contributor credits (#313),
  EN/ES user-manual parity (#128), ADR numbering enforced by CI (#303),
  the copilot redaction guarantee stated precisely as pseudonymization
  with a documented free-text gap (#361, #357), Node 22 in CI and BSL
  wording on every README (#363, #352).

### Fixed

- Production deploy hardening (#351): `docker-compose.prod.yml` pulls
  from `ghcr.io/dentalpin/dentalpin-*`, the namespace `release.yml`
  actually publishes to, instead of the stale personal one; the frontend
  image installs with `npm ci` and runs as `node` instead of root; Caddy
  sets HSTS, `X-Content-Type-Options`, `Referrer-Policy` and
  `frame-ancestors 'self'`; `.env.prod.example` pins a release instead of
  `latest` (#362, thanks @lamanji).
- Batch uninstall of a dependency pair no longer strands the dependent
  in `to_remove` (#286): the pending processor now runs removals in
  reverse topological order (dependents first), after installs and
  upgrades, so the dependent's backup runs while its tables still
  exist. Already-dropped tables are detected from the catalog rather
  than `pg_dump`'s stderr (#292, #308).
- Dev compose no longer runs the prod Nitro build, so 4 GB machines boot
  again (#321); the `module_layers` symlink resolves inside the frontend
  container (#293, #261); `frontend/modules.json` is guarded against
  clobbering (#283, #264); Nuxt devtools disabled in e2e (#284).
- Confirmed treatment plans stay schedulable in the appointment
  selector (#301, #108); patient warning flags refresh after saving the
  clinical history (#291, #274); the last local-only full-suite failure
  root-caused and fixed (#316, #188).

## [2.4.0] - 2026-08-24

### Added

- **Eight new optional modules** (all manual-install from the admin UI):
  - **`expenses`** — fixed office cost tracking with date filters,
    pagination and per-role grants (#245, thanks @lamanji).
  - **`lab_orders`** — lab work orders with status tracking; no
    hard-delete, status transitions gated, `received_date` stamped on
    the receive transition (#266, thanks @lamanji).
  - **`medical_reference`** — clinic-managed reference lists for
    allergies, medications, diseases and surgeries, integrated into the
    patient clinical history via slots (#216, thanks @lamanji).
  - **`contacts`** — directory of external labs, suppliers and
    providers (#214, thanks @lamanji).
  - **`patient_relationships`** — patient-to-patient family/guardian
    relationships on the patient summary (#208, thanks @lamanji).
  - **`recall_reminders`** — notifies patients by email when a recall
    is created, with a shipped default template (#189, thanks @lamanji).
  - **`india_gst`** — GST-compliant invoicing for Indian clinics:
    FY-scoped document numbering, turnover-based e-invoice
    applicability, CGST/SGST/IGST breakdown, Tamil PDF output and a
    Tamil Nadu demo fixture (#210, thanks @tresundios).
  - **`integrations`** — outbound webhook subscriptions with outbox
    delivery and API tokens; first trigger is `appointment.completed`
    (#65 Phase 1, PRs #246/#247, thanks @hirad121).
- **German (`de`) and Hungarian (`hu`) interfaces** — full core app,
  2418 keys each, dental-domain terminology reviewed against #131/#275.
  Module-layer keys fall back to English (instead of raw dotted keys)
  until their translations land; the same fallback softens fr/pt/ta
  drift (#276, thanks @ZoliQua).
- **Last-visit smart-card on the patient summary**, fed by a new
  `order=asc|desc` parameter on `GET /appointments` (#182, #251).
- **SSR renders the user's language**: the locale persists in a cookie
  and `Accept-Language` is honoured on first visit (#235, #249).

### Fixed

- **Security: production startup now rejects weak or default
  `SECRET_KEY` values** (GHSA-hcg9-cm67-2g8f, thanks @hirad121).
- **Billing/budget consistency batch**: a treatment plan now owns the
  lines of its linked quote — edits flow one way and conflicting edits
  get a 409 (#176, #177); quotes show and carry net prices per line
  with VAT applied on the discounted base (#181); voiding, deleting or
  crediting an invoice releases the quote lines it consumed (#175); the
  first invoice is no longer blocked for patients with a DNI but no
  billing tax id (#206); invoice PDF footer time, VAT formatting and
  exemption clause corrected (#204); legacy `on_account` allocations
  backfilled into their budget target (#180).
- **Catalog**: price, VAT and status of system treatments are editable
  again (#237), and the treatment modal no longer 422s on mapped
  treatments by sending legacy `visualization_rules`.
- **Reports**: "work completed" derives from fully invoiced quotes
  scoped to the patient (#242); week-glance deltas no longer NaN on
  string decimals (#201).
- **Patients**: `last_visit` counts completed appointments only, and
  the patient list reflects it (#257).
- **UI polish batch** from a fresh-install E2E run (#203) and overlay
  module slots wrapped in `ClientOnly` to stop hydration crashes
  (#258).

## [2.3.1] - 2026-08-20

### Fixed

- **Non-tooth treatments are addable to treatment plans** (#215). Global
  catalog items (limpieza dental, primera visita, radiografía
  panorámica, blanqueamientos, prótesis…) never reached the plan's
  treatment bar: `/catalog/odontogram-treatments` dropped every item
  without an odontogram mapping, and the odontogram service refused to
  create a `Treatment` from unmapped items. The endpoint now returns
  unmapped global-scope items (nullable mapping fields), the service
  falls back to the internal `clinical_type="other"` for global scopes,
  and the "Boca completa" tab groups the ~40 global treatments by
  clinical category with a search filter and an arch picker for
  per-arch items. Demo seeds now write these plan treatments with their
  real scope/arch instead of fake tooth-scoped rows.
- **Patient summary "Diagnoses" card translates clinical types** — it
  pointed at an i18n namespace that never existed, so every label
  rendered as the humanized raw key ("filling composite").

### Added

- **Onboarding: "Treatment catalog" step loads the default catalog inline.**
  The dashboard card's *Set up* opens a dialog with *Load default
  catalog* (VAT, categories and reference treatments for the clinic
  country) or *I will create my own*, instead of only linking to Settings.

## [2.3.0] - 2026-08-18

### Added

- **First-run onboarding redesign** (`/setup`, dashboard "Puesta en
  marcha" card, guided mode, invite links). See
  [`docs/features/onboarding.md`](docs/features/onboarding.md) and
  [ADR 0018](docs/adr/0018-onboarding-seeding-and-state.md).
  - `/setup` asks for the country and derives timezone, currency,
    tax-id format and VAT preset (Spain full preset; generic fallback);
    NIF/CIF checksum warning; UI language switcher in the wizard.
  - `POST /auth/setup` publishes `clinic.created`; catalog, billing,
    agenda and schedules seed their defaults (VAT + catalog, `FAC`/`RECT`
    series, one cabinet, Mon–Fri hours) so the clinic is operative on
    first login.
  - Dashboard card for admins with progress, per-step *Configurar* /
    *Omitir*, inline mini-modals (cabinets, hours, team), optional
    group, *Modo guiado* sticky bar. State stored per clinic in
    `clinic.settings.onboarding` (`PATCH /auth/clinic/settings/onboarding`);
    localStorage dismissal removed.
  - Module getting-started rules: catalog, invoice series, clinic
    hours, SMTP (optional), first patient (optional), VeriFactu
    suggestion for ES (optional).
  - Team invite links without email: `POST /auth/users/{id}/invite-link`
    + public `POST /auth/set-password`; `UserCreate.password` optional;
    `/set-password` page; "access link" row action doubles as an
    admin-driven password reset.
- **Treatment categories can be managed from the UI** (#190).
  Settings → Catalog → *Categorías*: create, rename, reorder,
  deactivate and reactivate. The category CRUD API existed with no
  screen behind it, and the treatment form requires a category, so a
  clinic with none could not create a single treatment.
- **"Load default catalog"** (#190). `POST /catalog/seed` (admin) adds
  the stock VAT types, categories and reference treatments for the
  clinic's country — only what is missing, safe to repeat. Offered in
  the empty state of Settings → Catalog, where the getting-started
  card already sends you. This is the repair path for installs created
  on 2.2.x (which seeded nothing on setup) or where the automatic seed
  failed.
- **Payments: reallocate a collection** from the patient ledger
  ("Asignar a presupuesto…") and pick the destination when recording
  one (`AllocationTargetSelect`), instead of typing a budget UUID (#178).

### Fixed

- **One collection now updates every surface** (#178). Recording a
  payment on an invoice, on a quote or on account converged on
  different tables and never met: invoice payments ignored the
  invoice's budget, quote payments never reached the invoice, refunds
  left the invoice status stale and the patient billing summary
  ignored refunds. Billing now mirrors payment allocations onto the
  budget's open invoices, invoices issued from a quote sweep the
  anticipos already collected (they may be born *paid*), and refunds
  are reflected everywhere. No schema change.
- **Event handlers that silently did nothing** (#183). Handlers that
  opened their own DB session ran before the publisher committed and
  could not see its rows. Two were live production bugs: recall
  auto-link on scheduling had never worked (FK violation swallowed by
  the handler) and the welcome message on patient creation was never
  queued. 23 handlers now run inside the publisher's transaction
  ([ADR 0019](docs/adr/0019-transactional-event-handlers.md)); a CI
  guard fails when a publisher of a transactional event forgets to
  forward its session. Also removes the `SKIP LOCKED` / commit-first
  workarounds that only existed because of the second session, and an
  earned-revenue entry can no longer outlive a treatment whose request
  rolled back.
- **Production frontend image ships every module layer** (#174).
  Modules installed after the image was built (e.g. `accounting_export`
  on the demo) had no page and a raw sidebar label. The prod build now
  bakes all layers; the backend's active-module list decides what is
  visible, and permissions of inactive modules no longer surface
  settings cards.
- **Reactivating a deactivated treatment category** returned 404
  (#190).
- **Nuxt typecheck** of the host app is clean again (8 stale errors);
  the module-layer backlog is tracked in #184.

### Changed

- **Module authoring docs no longer teach "publish after commit"** —
  every module `events.md` states the mode each handler runs in, and
  `creating-modules.md` §6 carries the decision tree and the savepoint
  pattern (#183).

## [2.2.2] - 2026-08-15

### Fixed

- **Quote discounts now reach the treatment plan and the invoice**
  (#167). Reported on the quote → plan → invoice path:
  - Accepting a quote with line and/or global discounts rescales the
    plan's pending sessions to the accepted amounts, so completing a
    session books the discounted price into the patient's earned
    ledger instead of the catalog price. The plan list shows the
    catalog price struck through next to the effective one.
  - Treatments and sessions can no longer be completed while the plan
    is *Draft* or *Pending acceptance* — the API answers 400 and the
    UI hides the action until the plan is *In progress*.
  - Invoices created from a quote now carry the line discount **and**
    the global discount (prorated per line, ex-tax) — the invoice bills
    what the patient signed. Absolute discounts are prorated on partial
    invoicing (no more double charge across two invoices) and can never
    push a line below zero. The from-budget preview matches the
    resulting invoice.
- **Clearing a quote line's discount via the API was ignored.**
  `PUT /budgets/{id}/items/{item_id}` now honours an explicit `null` on
  nullable fields (discount, tooth, surfaces, notes).
- **Appointment hours rendered in the device timezone on mobile.** The
  mobile day view, kanban, home tiles and lists now show clinic
  wall-clock hours on every device, like the desktop grid.

### Added

- **Tamil (ta) UI locale** across the app, email templates and demo
  seeds (#165). Thanks @tresundios.
- **`DEMO_MODE`** — the public demo blocks user edits/removal and module
  install/uninstall/restart so one visitor cannot break it for everyone.

### Changed

- **License**: production use is granted via a standard BSL 1.1
  *Additional Use Grant* (self-hosting and per-client deployments are
  affirmatively permitted; the SaaS restriction is unchanged).

## [2.2.1] - 2026-08-09

### Fixed

- **Plan and quote lifecycles drifted apart on reject/resend/cancel**
  (#162). Three sync gaps reported during functional testing of the
  renegotiation workflow:
  - Reactivating a rejected treatment plan and confirming it again
    never generated a new quote — the plan stayed tied to the old
    rejected one. Re-confirming now provisions a fresh quote and
    relinks the plan (the documented renegotiation flow had the same
    stale-link bug and is fixed too).
  - Accepting a new quote version (the *Resend* flow) did not advance
    the plan: the version chain never carried the plan link. The plan
    now follows the new version, and a plan closed as *rejected by the
    patient* returns to *In progress* automatically when the patient
    accepts the resent quote.
  - Cancelling a quote directly from the Quotes module left the plan
    stuck in *Pending acceptance* forever. The linked plan now returns
    to *Draft*, ready to edit and re-confirm.
- **Reopening a plan whose quote had expired returned a 500.** The
  invalid `expired → cancelled` budget transition is now skipped.
- **Terminal quotes no longer freeze their plan.** Only *sent* or
  *accepted* quotes lock the plan for editing; cancelled, rejected and
  expired ones are history.

### Added

- **"Resend" button on the quote detail page** — clones a rejected,
  expired or cancelled quote into a new draft version (with a fresh
  public link) and navigates to it. Available in all four UI languages.

## [2.2.0] - 2026-08-01

### Added

- **Portuguese (pt-PT) translation.** The fourth UI language after
  Spanish, English and French. Ships the ~2,340-key core locale plus a
  `pt.json` for each of the eleven module layers, so every screen the
  modules contribute is covered too, and the language appears in
  Settings → Account → Language with no further configuration. Patient
  communications can also be switched to Portuguese: the clinic-wide
  communications language accepts `pt` and the full set of transactional
  email templates (appointment confirmation / reminder / cancellation,
  quote sent / accepted, welcome, morning digest, Verifactu alerts) is
  translated. Nuxt UI's own `pt` locale is wired in so date pickers and
  built-in component strings follow. Backend catalog-name resolution
  gained a `pt` fallback, so treatments named in Portuguese resolve on
  invoices, plans, the timeline and the agent tools rather than silently
  falling back to the internal code.

  Not included: the user manual and the demo seed data stay on
  `es/en/fr`, matching how French shipped.

### Fixed

- **Multi-session treatments were charged double.** Completing the last
  step of a multi-session treatment (e.g. an implant with surgery,
  abutment and crown steps) re-recorded the full parent price on top of
  the amounts already charged per session, so a 1,100 € treatment showed
  as 2,200 € owed. Each session now books only its own amount and the
  total always equals the sum of the sessions. The reverse flow is also
  covered: marking the treatment performed from the odontogram charges
  it once in full and auto-cancels its pending sessions. **Upgrading
  repairs affected ledgers automatically** — the migration removes the
  duplicate charges this bug created; no manual action needed.

- Published images were `amd64` only, so `docker compose up` failed at the
  very first command on Apple Silicon and on ARM VPS instances (Hetzner's
  CAX line, the cheapest in Europe and popular with self-hosters) with a
  bare `no matching manifest for linux/arm64/v8`. Each architecture now
  builds on its own native runner and a merge step publishes one manifest
  list per image, verified to carry both before the release is cut.

## [2.1.0] - 2026-07-28

First release cut through the automated pipeline. The eleven modules that
landed since 2.0.0 — payments, copilot, verifactu, recalls, schedules,
notifications, periodontogram, clinical_notes, accounting_export,
migration_import, whatsapp_kapso — are listed per-PR in the generated
release notes and documented in their own module CHANGELOGs; the
narrative version of that work belongs to the next major.

### Added

- **Prebuilt images and a one-command install.** Tagging a release now
  builds and publishes `ghcr.io/dentalpin/dentalpin-backend` and
  `-frontend`, and publishes the GitHub Release with notes taken from
  this file. `docker-compose.prod.yml` runs the stack straight from those
  images with no clone and no build; a Caddy container fronts both
  services on a single origin, so TLS is provisioned automatically from
  `PUBLIC_URL` and there is no CORS to configure. One image serves every
  deployment — Nuxt overrides `runtimeConfig.public.apiBaseUrl` from
  `NUXT_PUBLIC_API_BASE_URL` at boot rather than baking the URL in.

- **First-time setup assistant** (issue #85). A fresh install (no users)
  now bootstraps from the UI: `GET /api/v1/auth/setup/status` reports
  whether the system is initialized, and `POST /api/v1/auth/setup`
  atomically creates the first clinic + admin user + admin membership and
  returns tokens. The endpoint is self-closing (409 once any account
  exists). The frontend redirects unauthenticated visitors of an empty
  system to a 2-step `/setup` wizard (admin account → clinic basics);
  remaining configuration is handled by the existing onboarding checklist.

### Changed

- Removed the public `POST /api/v1/auth/register` endpoint. It created
  orphan users with no clinic membership (unusable, and unused by the UI);
  the first-run setup assistant replaces it.

- Alembic history squashed. The 29-migration main-linear chain
  inherited from Fase A collapsed into one `0001_core_initial` for
  core tables + 11 module-owned initials under
  `backend/app/modules/<name>/migrations/versions/<mod>_0001_initial.py`.
  Each module's initial lives in its own package so community module
  authors can pattern-match their own migrations on the official
  examples. Cross-module FKs live on the "late" side — the only
  circular dep (`appointment_treatments.planned_treatment_item_id`
  → `planned_treatment_items`) is created in `tp_0001` after both
  tables exist. Round-trip `upgrade head → downgrade base → upgrade
  head` is clean and `test_alembic_roundtrip` no longer xfails.

### Fixed

- `docker-compose.yml` hardcoded `http://localhost:8000` as the frontend's
  API base (build arg + runtime env), so the documented `API_BASE_URL` in
  `.env` had no effect and the app was unreachable from any device other
  than the Docker host — the browser resolved `localhost` to itself.
  Both now read `${API_BASE_URL:-http://localhost:8000}`.

- Clinic timezone selector only offered 15 curated European/American
  zones. It now lists the runtime's full IANA set (`Intl.supportedValuesOf`)
  in a searchable `USelectMenu`; the backend already validated against
  `zoneinfo`, so any IANA id was accepted all along.

## [2.0.0] - 2026-04-21

First release on the post-Fase-B module architecture. Covers the
full Fase B refactor (B.1 → B.6), the hardening pass (B.7), and the
Playwright E2E smoke suite (B.8). `main` is stable against the
12-module layout; the `clinical` module is gone.

### Added

- **Module `patients`** (`auto_install: True, removable: False`) —
  Patient identity, demographics, billing info. Endpoints under
  `/api/v1/patients/*`. Permissions under `patients.*`.
- **Module `patients_clinical`** (`auto_install: True, removable: True`)
  — normalized medical history with 7 tables
  (`patients_clinical_medical_context`, `_allergy`, `_medication`,
  `_systemic_disease`, `_surgical_history`, `_emergency_contact`,
  `_legal_guardian`). Endpoints under `/api/v1/patients_clinical/*`.
  Alerts (`/alerts`) now derive from real rows — actual SQL analytics
  over allergies / diseases is possible.
- **Module `agenda`** (`auto_install: True, removable: True`) —
  Appointment, AppointmentTreatment, Cabinet. Cabinets promoted from
  the `clinic.cabinets` JSONB to a real table with FK
  (`appointments.cabinet_id`). Endpoints under `/api/v1/agenda/*`.
- **Module `patient_timeline`** (`auto_install: True, removable: True`)
  — cross-module audit log, populated via event subscriptions.
  Endpoints under `/api/v1/patient_timeline/*`.
- Clinic metadata endpoints moved into core auth:
  `GET/PUT /api/v1/auth/clinics`.
- Nuxt layer support for every official module. Each module now ships
  `<module>/frontend/{pages,components,composables,i18n}` and is
  auto-discovered at boot via `modules.json`.
- New pytest marker `alembic_roundtrip` for the full
  `base → head → base → head` migration-chain check; excluded from
  the default pytest run, executed as a dedicated CI step.
- CI pipeline gains `manifest-consistency` and `frontend-typecheck`
  jobs (Nuxt `prepare` pass that catches broken Vue/TS imports across
  module layers).
- Playwright browser E2E suite under `frontend/tests/e2e/` — 16
  smoke tests covering admin navigation across every module layer,
  patient detail rendering, and per-role sidebar visibility. CI `e2e`
  job boots docker-compose + seeds demo + runs Playwright.
  `./scripts/e2e.sh` wrapper for local runs.

### Changed

- **Breaking — API paths**
  - `GET /api/v1/clinical/patients/*` → `GET /api/v1/patients/*`
  - `.../medical-history`, `.../alerts`, `.../emergency-contact`,
    `.../legal-guardian` → `/api/v1/patients_clinical/patients/{id}/...`
  - `GET /api/v1/clinical/appointments/*` → `/api/v1/agenda/appointments/*`
  - `GET /api/v1/clinical/clinics/*` → `/api/v1/auth/clinics/*`
  - Patient timeline read at `/api/v1/patient_timeline/patients/{id}`
- **Breaking — permissions**
  - `clinical.patients.*` → `patients.*`
  - `clinical.patients.medical.*` → `patients_clinical.medical.*`
  - `clinical.patients.emergency.*` → `patients_clinical.emergency.*`
  - `clinical.appointments.*` → `agenda.appointments.*`
  - `clinical.appointments.cabinets.*` → `agenda.cabinets.*`
- Every official module manifest's `depends` rewritten against the
  real modules (patients / agenda / catalog / budget) instead of the
  now-removed `clinical`.
- `Patient.active_alerts` property removed (alerts compute via
  `PatientsClinicalService.compute_alerts`).
- Dashboard + Settings sidebar entries are host-owned (see
  `frontend/app/utils/moduleRegistry.ts::HOST_NAV`); modules no
  longer publish `/` or `/settings`.
- Auth rate limiter only activates in `ENVIRONMENT=production`.
  Dev + test runs were tripping the 5/min `/login` cap during manual
  reloads and Playwright runs; production semantics unchanged.

### Removed

- **Breaking — module `clinical`** — fully deleted. All downstream
  depends point at the real owning modules.
- `patients.medical_history`, `patients.emergency_contact`,
  `patients.legal_guardian` JSONB columns dropped — data migrated to
  the normalized `patients_clinical_*` tables in
  `w3x4y5z6a7b8_add_patients_clinical_tables.py`.
- `clinic.cabinets` JSONB column dropped — replaced by the `cabinets`
  table in `v2w3x4y5z6a7_add_cabinets_table.py`.

### Frontend layer conventions

- Each layer's `nuxt.config.ts` must register
  `components: [{path: './components', pathPrefix: false}]`; the host
  overrides Nuxt's default auto-scan so this is load-bearing.
- Cross-layer type imports use `~~/app/types` (rootDir-relative, = host
  frontend) instead of `~/types` (srcDir-relative, which would scope
  to the current layer).

### Known gaps (deferred)

- Alembic chain still lives as a single main-linear list. The squash
  that breaks it into per-module branches (one clean initial per
  module) is deferred; `test_alembic_roundtrip` is `xfail` until
  then and exists purely to hold the infrastructure in place.
- Docs (`docs/diagrams/*`, `CLAUDE.md` examples) still reference the
  old `/api/v1/clinical/*` paths in a handful of illustrative spots;
  the primary `docs/technical/creating-modules.md` and `docs/technical/core-api.md` are
  up to date.
