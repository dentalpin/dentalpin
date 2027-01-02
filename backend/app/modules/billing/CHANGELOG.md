# Changelog - billing module

## Unreleased

- fix(#2013): Keep issued invoices collectible after their underlying quote closes.

- fix(#2004): expose per-link `refunded_amount` and `net_amount` on `InvoicePaymentResponse` (computed via `refund_shares_for_payments`, so refunds made after the link count too) and mark refunded / partially refunded payment lines with the original amount struck through, the net amount and a badge on the invoice detail and on the patient billing summary.
- fix(#1840): subscribe to `odontogram.treatment.deleted` (transactional) and refuse direct odontogram deletion (409) when an active invoice covers a budget item for that treatment.

- feat(#2010): add a quick View PDF preview action to every invoice list row and mobile card, reusing `PdfPreviewModal` (watermarked draft preview for drafts, real PDF for issued documents) without navigating away.
- fix(#689): `InvoiceWorkflowService.issue_invoice` now derives the invoice number and `fiscal_year` from the effective `issue_date`, and `InvoiceNumberService.generate_number` refuses backdating into a fiscal year earlier than a `reset_yearly` series's `last_reset_year` (400 `InvoiceWorkflowError`).
- fix(#1029): quantize invoice item totals and prorated budget discounts with `ROUND_HALF_UP` in `InvoiceService.calculate_item_totals` and `create_from_budget`, keeping in-memory arithmetic aligned with Postgres `NUMERIC(10,2)` and `budget.pricing`.
- feat(#1714): Preview draft and issued invoices in the detail menu. Share the same invoice renderer with outgoing email.
- fix(#1907): the Invoice from quote page's row totals and summary round each line to cents and sum the rounded lines (shared `utils/lineAmounts.ts`, prorated quote discount billed in cents), so the preview shows the totals of the invoice it creates.
- fix(#1915): Invoice list searches ignore case and accents in patient names.
- fix(#1953): `invoice.sent` carries `sent_by` (the acting user), so the activity journal names who sent the invoice.
- fix(#1793): editing, deleting or voiding a draft, and editing its lines, lock the invoice row (`get_invoice(for_update=True)`), so a change that races with issuing is refused with 400 instead of landing on an issued invoice. Issuing reads the lines and totals after taking the lock (it re-read only `status`).
- feat(#1963): Resolve invoice links at treatment level for plan deletion. Partial invoices and drafts protect all sessions of a linked treatment.

- fix(#1841, #1844): net live credit notes on the original invoice's derived `balance_due` (`max(total - credited_total - net_paid, 0)`), expose `credited_total` and `is_fully_credited` on `InvoiceResponse` and `InvoiceListResponse`, exclude fully credited originals from `open_receivable_conditions` / `overdue_invoice_conditions` (shared with `reports` via `credited_totals_subquery` and `open_receivables`), keep fiscal `status` driven by payments only (`recalc_invoice_status` uses `total - total_paid`), reject payments (`POST /invoices/{id}/payments`, `POST /invoices/{id}/apply-on-account`, and `payment_bridge`) on fully credited originals and cap partial ones to the net balance, and render "Credited" / "Partially credited" badges while hiding payment actions when fully credited.

- fix(#1631): the new invoice page preselects the patient given in `?patient_id=` (the patient billing card links with it), as the new quote page does.
- feat(#1875): contributes a provider to the global record search (`billing/search.py`).
- feat(#1885): the patient file's invoice table sorts by any column (number, date, status, total, pending) from its header, across every page. `GET /invoices?sort=` accepts three new fields: `date` (the date shown: issue date, or creation date for drafts), `status` (workflow order) and `balance_due`, which is computed server-side and only together with `patient_id` (422 otherwise). Ties fall back to the newest invoice, so migrated rows that share a creation date keep a stable order. The patient table defaults to the date, newest first, and "Ver factura" no longer wraps onto two lines.
- fix(#1810): opening an invoice right after another one shows the skeleton, then the invoice or "not found", instead of the previous invoice (`fetchInvoice` drops a different invoice from the shared `invoices:current` state; the detail and edit pages render only the invoice whose id is the route's).
- fix(security): item, recipient and note text is escaped in the invoice PDF, and PDFs render through `app.core.pdf_render`, which only loads `data:` images.
- fix(#1836): issuing an invoice created from a quote that already had a payment (`POST /invoices/{id}/issue`) answered 500 (`MissingGreenlet` serialising `patient`/`budget`) although the invoice was issued and the payment linked. The anticipo sweep leaves the invoice's relations unloaded; the endpoint now reloads the invoice after the commit and returns its real `total_paid` / `balance_due` (it returned 0 before).
- feat(#1779): issuing a manual invoice with available on-account payments offers a choice to apply a specific amount or issue without applying. The issue API requires explicit opt-in and rechecks the available balance, capped at the confirmed amount. Applied payment IDs and amounts are recorded in the issue history and patient timeline.

- feat(#1703): the invoice PDF header takes the display name, phone, email and logo from the document letterhead when set; legal name (now printed), tax ID and registered address always come from the clinic profile. Noto Sans first in the font stack.
- fix(#1684): `BillingComplianceHook.national_id_is_tax_id` (default `True`) lets a country hook say a patient's national ID is not a tax ID; the issue snapshot and the draft PDF then copy only the explicit billing tax ID.

- feat(#1688): set browser tab titles for `/invoices` (`Invoices · DentalPin`) and `/invoices/[id]` (invoice number, e.g. `FAC-2026-0001 · DentalPin`, falling back to `Invoices · DentalPin` while loading or for unnumbered drafts).
- feat(#1637): apply existing on-account payments to issued/partial manual (non-budget) invoices without duplicating money. Adds `GET /api/v1/billing/invoices/{invoice_id}/on-account-candidates` and `POST /api/v1/billing/invoices/{invoice_id}/apply-on-account` (row-locked, net of refunds, FIFO or explicit payment selection), an **Apply payments on account** action + FIFO modal and balance hint on `/invoices/[id]`, and a duplicate-payment warning with a one-click switch inside the record-payment modal.

- fix(#1627): issuing copies the patient's billing data to the draft before the country hook validates it. With Verifactu enabled, an invoice over 400 € was refused as "without NIF" although the patient had one.
- fix(#1627): Expose the clinic’s recipient tax ID requirement on invoice detail and via `GET /issue-requirements`. Guide users to complete required billing data or keep Issue available when a country hook decides.
- fix(#1622): an invoice's billing address falls back to the patient's own address when the patient has no billing address, like the name, tax id and email already do; invoices for patients who only filled in their personal address printed no recipient address.

- fix(#1563): a quote line invoiced in parts adds up to the quote. `create_from_budget` gives the part that invoices the line's last remaining units what is left of the line's discount (quote discount less the discount on its live invoices, credit notes netted, voided/deleted ones ignored) instead of a fresh prorated share; three 1-unit invoices of 3 x 100 with 10 off summed 290.01 against a 290.00 quote. A percentage-only line discount switches to absolute on that part only when the percentage would not land on the remainder.
- fix(#1569): `payment_bridge._open_invoices` re-reads only the locked invoices' columns (`refresh(attribute_names=...)`) instead of `populate_existing`, which reset the `patient`/`budget` relationships `POST /invoices/{id}/issue` had eager-loaded; issuing an invoice whose quote had a payment answered 500 (MissingGreenlet in `InvoiceResponse`) after committing the issue.
- fix(#1030): `imputed_link_amounts` / `refund_predates_link`: a link's amount less its share of refunds recorded before the link was made, i.e. what it brought to the invoice. The invoice detail and `GET /invoices/{id}/payments` return it per link as `imputed_amount`, and the invoice page and the patient Billing tab show it instead of the raw link amount (a 500 invoice paid from a 1000 payment refunded 500 showed a 1000 payment row).
- fix(#1030): the budget ↔ invoice bridge imputes net of refunds. `reconcile_payment` sizes each new link so its net, after its `allocate_refunds` share, covers the invoice balance (1000 collected, 500 refunded: a 500 invoice gets a 1000 link and is paid); a fully refunded payment is no longer linked. `payment.refunded` now also runs `reconcile_payment` (budget locks first), so a refund of the unimputed part re-imputes the rest onto the reopened invoice.
- fix(#1465): `PUT /invoices/{id}/items/{item_id}` accepts `catalog_item_id` (checked against the clinic), `tooth_number` and `surfaces`; an explicit `null` clears them, an omitted key keeps them. The line edit modal sends them, so a changed treatment, tooth or surfaces is no longer dropped while the modal reports "updated".
- fix(#1492): emptying an invoice series' description in the edit dialog clears it. `handleUpdate` sent `description || undefined`, which dropped the key, and `PUT /series/{id}` reads a missing key as unchanged; it now sends `null`.
- fix(#1344): the invoice PDF accepts `item_annotations` from a country compliance hook (`{str(item_id): [str, ...]}`), printed and escaped under each line's description; india_gst uses it for SAC codes.
- feat(i18n): Chinese (zh-CN) invoice and credit-note PDF labels, with a CJK font fallback.

- fix(#1372): the invoice search splits the query into terms and every term must match the invoice number or the patient's first or last name, so "First Last", "Last First" and part of a double surname find the patient, as in the patient list. The whole string used to be matched against each field, so a full name found nothing.
- feat(#1329): Persian (`fa`) labels for the invoice PDF, printed right to left through the shared `RTL_LOCALES` list.

- fix(#1388): creating a new default invoice series (`POST /series`) now sets `is_default = False` on existing defaults of the same `series_type`. `create_series` previously locked existing defaults with `FOR UPDATE` without clearing their flag, leaving two active defaults and causing `get_default_series` to fail with `MultipleResultsFound` when issuing an invoice without an explicit series.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1343): a saved default payment term is used by the next new invoice without a page reload (the generic `SettingsModuleForm` merges the saved values into the cached clinic settings).
- fix(#1315): a refund of one payment is split over its invoices in cents that add up to the refund (`allocate_refunds` splits the running total of its refunds, so a payment refunded in parts returns every invoice to zero, and no share is negative); `reconcile_payment` recomputes every invoice still linked to the payment.
- fix: an invoice payment (`POST /invoices/{id}/payments`) without `payment_date` is dated on the clinic's day, not the server's UTC day (filled by `payments.record_payment`).
- fix(#1245): the invoice search: a typed `%` or `_` now matches literally, as in payments (#1033). `%` used to list every row, and `ana_lopez` also matched `ana.lopez`.
- fix(#1273): the invoice series settings page and its create/edit/reset buttons follow `billing.admin` (the API gate) instead of admin-only permissions, so a dentist can manage series.
- fix(#1241): a percentage invoice line discount above 100 is refused (422, or 400 for a partial update) instead of giving a negative line that could be issued.
- fix(#1201): new `open_receivable_conditions` (issued/partial, not history, not a credit note); `overdue_invoice_conditions` builds on it, and the reports' aging buckets use it.
- fix(#1184): switching `reset_yearly` on for a continuous series (`PUT /series/{id}`) restarted its numbering mid-year, because the series still carried its creation year in `last_reset_year`; the next invoice reused an already-issued number's sequential (FAC-2027-0001 after FAC-2027-0003) and the one after hit `ix_invoices_clinic_number_unique`. `update_series` now sets `last_reset_year` to the clinic's current year on the off→on switch, so the count carries on and resets next January.
- fix(#1180): invoice PDF dates follow the PDF locale (`2026. 11. 26.` in Hungarian, `26.11.2026` in German/Polish) through the shared `app.core.pdf_locales.format_pdf_date`; es/en keep dd/mm/yyyy.
- fix(#1179): credit notes are no longer created with a hard-coded Spanish public note ("Rectificación de factura …"); the PDF's localized "corrects invoice" line already names the original.
- fix(#1176): the invoice list's overdue flag and days-overdue count read `due_date` as local midnight (`parseDateOnly`), so west of UTC an invoice no longer turns overdue the evening before its due date.
- fix(#1151): `PUT /series/{id}` with `reset_yearly`, `is_default` or `is_active` set to `null` is a 422; it used to hit the NOT NULL column and come back as the duplicate-prefix 409.
- fix(#1160): the invoice's patient brief includes `phone`, so the Send dialog offers WhatsApp when the patient has a phone.

- fix(#1032): the New invoice page's row totals and summary apply line discounts (percentage and absolute) before VAT, rounded per line like the saved draft; the item modals' previews share the same helper (`utils/lineAmounts.ts`).

- fix(#1103): the draft invoice PDF printed "None" as the billing name and an empty address; it now shows the patient billing data that issuing snapshots (shared `patient_billing_snapshot` helper).
- fix(#1028): a treatment added to an invoice starts with its own VAT type; the default (exempt in the Spanish seed) is only the fallback.
- fix(#1016): a 0-day payment term survives invoicing from a quote (`or 30`) and the draft edit page, and clearing a draft's due date or notes clears them.
- fix(#1015): the invoice PDF downloads when the series prefix has a character outside latin-1.
- fix(#1013): the over-credit check compares in cents (a full note of a total that rounded down was refused), and a negative discount shows with the right sign on the invoice page and the PDF.

- fix(#1013): a credit note's absolute discount takes the line's sign. `min(value, negative subtotal)` made the discount the whole line, so the note credited 0.00. A partial note takes its share of the discount.
- fix(#989): an invoice's paid amount and balance are in cents also after a proportional refund share, so the offered balance is payable.

- fix(#989): `POST /invoices/{id}/payments` accepts at most two decimals, like the payments endpoints.
- fix(#1090): an issued credit note is never overdue. `overdue_invoice_conditions` is the one overdue predicate (it excludes `credit_note_for_id IS NOT NULL`); the `overdue` list filter uses it, list rows carry `credit_note_for_id`, and the list/detail overdue markers skip credit notes.

- fix(#988): `InvoiceService.list_for_export` also eager-loads each allocated payment's refunds, for the accounting export.

- Audit authenticated invoice PDF previews and downloads. (#903).

- feat(#877): show imported invoices as historical and read-only, with no operational balance or accounting export.

- fix(#854): an invoice's `series_id` and a line's `vat_type_id` / `catalog_item_id` must belong to the clinic, else 400. Unknown ids were a 500 (FK); another clinic's VAT type was stored with a silent 0 % rate, its catalog item was embedded in the response, and its series left a draft that failed at issue.

- fix(#828): "Download PDF" on an invoice saved the file as `factura_….pdf_` on Windows. The filename regex kept the closing quote of `filename="….pdf"`, and the browser replaced the `"` with `_`.

- feat: the clinic's settings now drive the invoice defaults. The
  new-invoice and from-budget screens pre-fill the payment term with
  `default_payment_term_days` (settings registry, billing namespace of
  the clinic JSONB; the fallback stays 30 when unset and 0 remains a
  legal term for paid-up-front invoices). The invoice PDF renders
  `bank_account_info` as a payment-info block and `invoice_footer_text`
  as a footer line above the generation stamp when set - both
  HTML-escaped, multiline whitespace preserved. Four pure-HTML tests
  cover the escaping, the blank/non-string fallback and the per-locale
  label.

- feat: billing settings use the core settings registry (ADR 0042). The three settings are declared on the module and `GET/PUT /settings` delegate to `ClinicSettingsService`; the public contract is unchanged. A new Settings > Billing > Preferences page renders them from the declarations through the generic `SettingsModuleForm`; an emptied required integer blocks the save with an inline message.

- fix(#689): the first invoice of a new year on a `reset_yearly` series (the default) answered 500. `generate_number` restarts the counter at 1 each year, while `bil_0005` made `(series_id, sequential_number)` unique over the series' lifetime. The invoice now stores the year its sequential was drawn in (`fiscal_year`, the year the rendered number carries), and migration `bil_0006` backfills it (from the number, else the issue date) and replaces the backstop with `(series_id, fiscal_year, sequential_number)` `NULLS NOT DISTINCT`. `POST /series/{id}/reset` compares the new counter against this year's highest sequential on a yearly series, not against every year's. `generate_number` returns the year as a third value. A backdated `issue_date` still draws from the current year's counter; that policy is unchanged.

- fix(#768): the row locks in invoice numbering now re-read the locked row (`populate_existing`). A `SELECT … FOR UPDATE` on a row already in the session returned the cached instance with its pre-lock values: a second invoice issued at the same moment got the same number and answered 500.

- fix(#743): removing the discount of a draft invoice line in the edit modal did nothing. The modal sent `discount_type: undefined` for the "-" option, which drops the key, so the backend kept the old discount. It now sends `null`.
- fix(#769): an invoice could be credited any number of times; two full credit notes both issued. Creating or issuing a credit note now checks that all live credit notes of the invoice (drafts included, voided/deleted not) stay within its total, under a lock on the original invoice row, and answers 400 with the amount still creditable. The cap is on the total: a credit-note line has no link to its original line.

- fix(#750): `BillingComplianceHook.on_draft_item_deleted` (default no-op). `InvoiceItemService.delete_item` calls it on every registered hook before the DELETE, so a compliance module can remove its own per-line rows. India GST's draft SAC override made deleting that line answer 500.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix: date-only fields (`YYYY-MM-DD`) are parsed as local midnight
  (`parseDateOnly`, host `utils/wallClock.ts`) instead of `new Date(s)`, which
  is UTC midnight and rendered every such date one day early in zones behind
  UTC — all of the Americas.
- fix(#718): the `overdue` invoice filter compared due dates with the server's
  date (UTC); it now uses the clinic's calendar (`clinic_today_for`).
- fix: issuing without an explicit date stamped the **server's** date (UTC)
  on the invoice — tomorrow's date for a UTC-6 clinic from 18:00 local,
  yesterday's for a UTC+2 clinic until 02:00. The issue route now passes the
  clinic's calendar date (`app.core.utils.dates.clinic_today`), and the
  workflow uses it for both the default `issue_date` and the year in the
  number, so the two always agree. `InvoiceIssueRequest.issue_date` is now
  optional (`None` = the clinic's today).
- docs(#711): `docs/technical/billing/events.md` said the module publishes
  no events; it publishes `invoice.issued`, `invoice.paid` (read by
  verifactu) and `invoice.sent`. The Published table now lists all three
  with trigger, payload and subscribers.
- fix(#701): `InvoiceItemCreate.internal_code` (50),
  `InvoiceItem{Create,Update}.vat_exempt_reason` (200) and
  `InvoiceSeries{Create,Update}.description` (200) now carry the
  `max_length` their columns have. A longer value reached the INSERT and
  came back as a 500 (`StringDataRightTruncation`) instead of a 422 — the
  exemption reason and the pasted internal code are the realistic ones.

- fix: a duplicate invoice-series prefix is a 409 instead of a 500.
  Neither `POST /series` nor `PUT /series/{id}` caught the
  `uq_invoice_series_clinic_prefix` violation, so creating a series twice
  — or renaming one onto a prefix already in use — returned 500 with the
  raw asyncpg message in the response body. The constraint is
  `(clinic_id, prefix)`, so this also fires across series types. Found by
  a generated-request sweep of the write surface.

- feat(#657): owns the `billing` GDPR erasure coverage scope
  (`get_erasure_contributors()`). An issued invoice keeps its fiscal
  snapshot unchanged as bookkeeping law requires (Art. 17(3)(b)). The
  snapshot holds `billing_email` and `billing_tax_id` — the latter is the
  patient's national id, so `identity` now reports `retained` where the
  hardcoded row said `not_applicable`; `phone` is not held here and
  reports `not_applicable`.

- docs(#542): `docs/technical/billing/permissions.md` now documents why `dentist` holds `billing.admin` (series config, draft-only void, clinic billing settings) and corrects the `void` description to draft-only; grants unchanged.

- feat(i18n): Hindi (`hi`) locale: Hindi invoice PDF labels; `Noto Sans Devanagari` in the PDF font stack.
- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- feat(i18n): Telugu (`te`) invoice PDF labels; `Noto Sans Telugu` joins the PDF font stack.
- feat(#509): invoice PDF accepts `pt-BR`; captions reuse the `pt` labels.

- feat(#422): invoice PDF labels for every UI locale (fr/pt/de/hu/pl/it/ar, lifted from the layer `invoice.*` strings so PDF and screen agree); Arabic renders `dir="rtl"`.
- feat(#232): sidebar entry grouped under the Financials header (`nav.section` "financials").
- refactor(#441): `PDF_LOCALES` / `PDF_LOCALE_PATTERN` / the Babel locale map moved to `app/core/pdf_locales.py` so budget can share them without depending on billing. No behaviour change.

- fix: `GET /invoices/{id}/pdf` (and `/pdf/preview`) accept every UI locale instead of `es|en|ta` only — a pt/pl/it/de/hu/fr/ar UI got a 422 on "Download PDF". Labels fall back to English until translated (#422); amounts and dates use the locale's separators.

- fix: invoice send options exclude SMS via the shared
  `documentButtonsForPatient` composable (documents travel over
  email/WhatsApp only); the predicate lives in notifications so every
  document surface filters identically (issue #392).
- fix: `regenerate_after_party_change` results are persisted — `compliance_data` is reassigned instead of updated in place (plain JSONB does not track mutation), so the regenerated record shows on the invoice after a billing-party edit.

- fix: the discount-type select in the invoice item modals crashed on open — reka-ui rejects `''` as an item value; the 'no discount' option now uses `null`.

- fix(#326): the invoice-series onboarding rule carries `permission: 'billing.read'` — it no longer renders or fires its load for a clinic where billing isn't active.

- refactor(#126): invoice-line descriptions resolve catalog names through the shared `app.core.i18n_names.catalog_name` helper (same chain, one source of truth).

- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).


- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- feat(#287): invoice send accepts `send_method=whatsapp` with per-channel recipient validation; the send modal renders channel buttons from the clinic's manual channels.

- fix(#127): every icon-only button in the module's frontend has an i18n-sourced `aria-label` (screen readers announced them as just "button").

- i18n(#131/#275): invoice-line descriptions from catalog names now fall
  back to any non-empty translation after `es→en→fr→pt→ta`, so items
  created under a core-only locale (de, hu, and future ones) never
  degrade to "Unknown treatment".
- fix(#204): invoice PDF polish — the footer prints the real generation datetime in the clinic's timezone (`date.today()` through `%H:%M` always read "00:00"); the per-line VAT rate uses the same locale-aware formatting as the amounts (`0%`/`8,5%`, never `0.0%`); and the PDF endpoints prepend the lines' `VatType.legal_note` statutory clauses (e.g. the Spanish dental exemption, art. 20.Uno.5º LIVA) to the legal-notices block via `vat_legal_notes_for_invoice`.
- fix(#203): the back link on invoice detail/new rendered the raw key `actions.back` when arriving from the patient page — the key never existed in any locale; use `common.back` ("Volver").

- fix(#181): from-budget wizard — the per-row discount caption follows the quantity being invoiced and unselected rows show the quote's net price (after global discount). Invoice detail exposes `treatment_plan` (read-time lookup through the budget module, no FK) and links to the plan. Patient billing summary exposes `total_discount`.
- fix(#175): voiding or deleting a draft invoice, editing/removing one of its lines, or issuing a credit note now releases the quote lines it consumed. `BudgetItem.invoiced_quantity` is recomputed from the live invoice lines (`resync_invoiced_quantities`) instead of incremented on create; `create_from_budget` takes the budget row lock so two wizards can't over-invoice the same line.
- fix(#206): issue snapshot reads `Patient.effective_billing_*` (no duplicated name fallback). "Faltan datos" now shows on the from-budget wizard and turns the draft's *Emitir* action into *Completar datos*; every "edit patient billing" link opens the billing modal and returns to the invoice. Payment terms are hidden (form) and omitted (PDF, #204 §4) when the budget is fully collected / the invoice has no balance due.
- docs(#91): `BillingHookRegistry` docstring shows the real hook (`BaseModule.on_activate`) instead of the never-implemented `on_load/on_unload`.
- refactor(#184): the invoice edit page no longer casts the embedded patient brief to `Patient`; a `displayedPatient` computed falls back from the user's pick to the invoice brief, and `patient_id` is only sent when a different patient was actually chosen.
- fix(#184): type-check clean. `GET /invoices/{id}/payments` returns `InvoicePaymentDetailResponse` (link row + embedded `PaymentResponse`) — the patient billing summary rendered `payment_date`/`method` the link row never had; `InvoiceDetail.invoice_payments` mirrors the API (`payments` did not exist); invoices embed billing's own patient brief (`InvoicePatientBrief`, with billing fields); the from-budget page loads the full patient for the billing card (the budget brief has no billing fields, so it always showed the fallback); the new-invoice form drops the dead billing inputs the API ignores; readonly items typed `DeepReadonly` where only read.
- docs(#183): `on_clinic_created` documented as own-session — published after setup commits, and seeding series must not stretch the signup transaction.
- fix(#178): budget ↔ invoice bridge (`payment_bridge.py`). Payments
  allocated to a budget are imputed to that budget's open invoices
  (FIFO, preferring the invoice being collected on) and unlinked on
  reallocation, via a transactional `payment.allocated` subscriber;
  `issue_invoice` sweeps anticipos already collected on the quote into
  the new invoice; the orchestrator `POST /invoices/{id}/payments`
  allocates to `invoice.budget_id` when set (quote card now shows
  invoice collections). `payment.refunded` handler is transactional —
  invoice status actually moves on refund (it silently didn't before).
  Patient billing summary `total_paid` is refund-aware. Lock order:
  budget row → invoice rows.

- feat(onboarding): getting-started rule `invoice-series` (frontend plugin) — flags a clinic without invoice series.

- feat(onboarding): subscribe to `clinic.created` — auto-create default `FAC`/`RECT` series so the first invoice can be issued without visiting settings.

- fix(from-budget): invoices created from a quote now carry the quote's
  global discount (prorated per line, ex-tax) on top of the line
  discount; absolute line discounts are prorated by invoiced quantity
  (no more double-charging on partial invoicing); absolute discounts are
  clamped to the line subtotal. The wizard preview uses the budget API's
  `global_discount_share` so it matches the persisted invoice (issue #167).

- i18n: add `ta` fallback to invoice description resolution in
  service layer so Tamil-localized treatment names appear on invoices.

- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- fix(ui): surface the API error instead of a generic toast in the invoice pages (issue, void, credit note, send, delete, edit, create) and both PDF downloads.
  `catch {}` discarded the server's message, so any failure read as
  "Error" with no way to tell what went wrong. Now via
  `errorMessage()` / `errorDetail()`.

- i18n: add `pt` fallback to invoice description resolution in
  service layer so Portuguese-localized treatment names appear on invoices.

- i18n: add `fr` fallback to invoice description resolution in
  service layer so French-localized treatment names appear on invoices.

- fix(security): lock the invoice row `FOR UPDATE` on the payment and
  issue endpoints (audit S3/C2 + C4, #97). Two concurrent payments could
  both read the full `balance_due` and over-collect past the total; two
  concurrent issues of one draft could both pass the draft-only guard,
  burning a sequential number and chaining a duplicate AEAT record. The
  issue path also refreshes `status` under the lock so the second caller
  sees `issued`. Guard tests in `test_issue_and_payment_guards`.

- fix(migrations): add the invoice-number uniqueness backstop that the
  `Invoice` model comment already claimed existed (audit S3/C3, #93).
  New migration `bil_0005` creates two partial unique indexes —
  `ix_invoices_clinic_number_unique` on `(clinic_id, invoice_number)`
  and `ix_invoices_series_sequential_unique` on
  `(series_id, sequential_number)`, both `WHERE … IS NOT NULL` so drafts
  don't collide. Duplicate fiscal numbers are now rejected at the DB
  level, not just by the (serialized) generator. Model `__table_args__`
  updated to declare the indexes; misleading comment removed.

- feat(service): add `InvoiceService.list_for_export(clinic_id, date_from,
  date_to, statuses)` — non-paginated read returning non-draft invoices
  with items + allocated payments eager-loaded, for the new
  `accounting_export` module's gestoría hand-off. Read-only API on
  billing's own data; consumers never import billing models.

- feat(agents): expose `tools.py` for the copilot agentic layer —
  `list_invoices`, `get_invoice` (READ ONLY, `include_payments=False`).
  Invoice axis only per the off-books boundary; no issuing/voiding tools.

- refactor(invoices): dedup the ``toListItem`` builder (3 sites → 1 helper) in ``useInvoices``.
- refactor(invoices): drop the hardcoded Spanish ``PAYMENT_METHOD_LABELS`` map and route ``getPaymentMethodLabel`` through the new shared ``paymentMethodLabel`` util (reads the canonical ``invoice.payments.methods.*`` i18n keys; adds the missing ``insurance`` translation).
- refactor(types): drop the ``as unknown as Record<string, unknown>`` cast pattern (14 sites) in ``useInvoices`` now that ``useApi`` accepts ``object`` payloads.
- refactor(perms): migrate hardcoded ``can('billing.{read,write,admin}')`` strings on the invoice list and detail pages to ``PERMISSIONS.billing.*``.
- refactor(errors): switch ``catch (e: any)`` to ``catch (e: unknown)`` on the invoice detail page and route through the shared ``errorMessage`` helper.
- perf(invoices-list): drop the ``select_from(query.subquery())``
  count anti-pattern. ``COUNT(Invoice.id)`` runs directly over the
  filter set, and the search-by-patient-name join is added only to
  the count when ``search`` is active (no overhead otherwise).
- perf(pdf): ``InvoicePDFService.generate_pdf`` is now ``async`` and
  offloads the WeasyPrint render to ``asyncio.to_thread`` so a slow
  PDF (compliance QR, long invoices) no longer stalls the event
  loop. All call sites updated.
- docs(user-manual): reescribir pantallas con guía operativa (ES + EN).

### Added (lists redesign, 2026-05-14)

- `GET /api/v1/billing/invoices` accepts `sort=field:dir` (whitelist:
  `issue_date`, `due_date`, `total`, `created_at`, `invoice_number`).
- `/invoices` list page rewritten on `DataListLayout` + `FilterBar` +
  `useListQuery`. Card view <md, URL-synced filters, sort dropdown,
  date range filter in the main toolbar. Existing compliance slots
  (`invoice.list.toolbar.filters`, `invoice.list.row.meta`)
  preserved.

- **Payment domain extracted to its own `payments` module (issue #53, ADR 0010).**
  - Billing no longer owns the `Payment` model, `PaymentService`, or
    `InvoiceWorkflowService.record_payment` / `void_payment`. Those move
    to `app.modules.payments`.
  - New `InvoicePayment` model + `bil_0004_invoice_payments` migration —
    one row per imputation of a Payment to an Invoice. Multiple rows
    per invoice (parcial cobros) and per payment (allocations across
    invoices) are supported.
  - `Invoice.total_paid` / `Invoice.balance_due` columns dropped. The
    values are computed by `BillingService.compute_paid_summary` from
    `invoice_payments` minus proportional refunds.
  - New endpoint `POST /api/v1/billing/invoices/{id}/payments` is the
    "factura + cobro" orchestrator: it creates a Payment via the
    payments module, links it via `InvoicePayment`, and recomputes the
    invoice status. For anticipos against budgets, use the payments
    module directly.
  - New event subscription `payment.refunded` recomputes the invoice
    status of any invoice with an `InvoicePayment` pointing to the
    refunded payment.
  - `BillingComplianceHook.on_payment_recorded` was previously defined
    but never invoked. The new orchestrator now calls it after creating
    the link (placeholder until verifactu wires it up).
  - Manifest: `depends` now lists `"payments"`.

- `PatientBillingSummary` (patient detail → Administración → Facturación)
  now paginates invoices at page_size=20 with the shared `PaginationBar`,
  replacing the previous hard-coded `page_size: 100` single-page dump.
- **Generic compliance summary in invoice list** — `InvoiceListResponse`
  now exposes `compliance_data` (the same JSONB the model already
  carries). Compliance modules (Verifactu et al.) read it via slots
  to render their own badge in each row without billing knowing the
  shape per country.
- **Generic `compliance_severity` query filter** on
  `GET /api/v1/billing/invoices`. Whitelisted values
  (`ok|warning|pending|error`). Filter is country-agnostic — applies
  via JSONB path over any country key whose `severity` matches. The
  vocabulary is shared across compliance modules; billing never
  imports them.
- **Three new module slots** in the invoice screens for compliance
  modules to plug into:
  - `invoice.list.row.meta` — extra chip next to the status badge in
    each list row. Ctx: `{invoice, clinic}`.
  - `invoice.list.toolbar.filters` — extra filter widgets in the list
    toolbar. Ctx: `{severity, onChange, clinic}`.
  - `invoice.detail.header.meta` — extra badge next to the invoice
    number/status in the detail header. Ctx: `{invoice, clinic}`.
- **`PATCH /api/v1/billing/invoices/{id}/billing-party`** — edit
  `billing_name` / `billing_tax_id` / `billing_address` on an issued
  invoice when the country compliance hook signals the latest fiscal
  record is correctable (e.g. Verifactu `rejected`). Triggers the
  hook's `regenerate_after_party_change` so the user does not have to
  chase the compliance queue. Optimistic locking via
  `expected_updated_at`.
- **`Invoice.pdf_stale`** boolean (migration `bil_0002`). Compliance
  hooks set it to `True` after regenerating their fiscal record so
  the previously-rendered PDF (with stale QR / huella) is flagged in
  the UI for re-download.
- **`BillingComplianceHook` interface extended** with
  `can_edit_billing_party()` (gates the new PATCH endpoint) and
  `regenerate_after_party_change()` (re-renders the compliance
  record after a party edit). Default impls are no-ops so existing
  hooks keep working.
- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).
- `InvoicePDFService.generate_pdf()` accepts an optional
  `extra_pdf_data` dict produced by a registered
  `BillingComplianceHook.enhance_pdf_data()`. The PDF endpoints
  (`GET /invoices/{id}/pdf` and its preview sibling) now resolve the
  hook from `BillingHookRegistry` and forward its dict so country
  modules can inject a QR (`compliance_qr_png_b64`) and legal
  notices. Billing remains country-agnostic — it only reads the
  generic dict it receives.
- Invoice detail page exposes a generic `<ModuleSlot
  name="invoice.detail.compliance">` so country compliance modules
  (Verifactu-ES today, factur-x-FR or sdi-IT later) can render a
  status panel next to the totals without billing importing them.

## 0.1.0 — initial

- Invoice + credit note workflow with PDF generation.
- Payment recording (full and partial).
- `BillingComplianceHook` extension point for compliance modules.
- Events: `invoice.issued`, `invoice.sent`, `invoice.paid`.
