# Changelog — budget module

## Unreleased
- fix: `GET /public/budgets/{token}` answers with its own `PublicBudgetDetail` schema (the fields of `PublicBudget` in `usePublicBudget.ts`).
- fix(#1029): quantize line totals, global discount shares, and PDF line discounts with `ROUND_HALF_UP` (matching billing and Postgres `NUMERIC(10,2)`), so half-cent VAT totals no longer differ by 0.01 from invoices built from the quote.
- feat(#1948): register the "quotes awaiting an answer" counter of the Home Pending card from the module (`registerPendingCounter`).

- fix(#1840): subscribe to `odontogram.treatment.deleted` (transactional) and refuse direct odontogram deletion (409) when a live or invoiced `BudgetItem` references the treatment.

- feat(#1714): Preview quotes in the detail menu. Send a sent version again without a new version or a second status transition.
- fix(#1897): the quotes list marks a quote *Expired* only after its `valid_until` day, counted in calendar days from the clinic's today (`clinicToday`), as the server's `expired` filter does. It showed *Expired* during the whole last valid day and "Expires in 0d" the day before; the last day now reads *Expires today*. The *Expiring soon* filter sends the clinic's today and today+7 instead of the browser's.
- fix(#1915): Budget list searches ignore case and accents in patient names.
- fix(#1953): `budget.sent` carries `sent_by` and `budget.rejected` carries `rejected_by`, so the activity journal names who sent or rejected the quote. A reject on the public link sends `rejected_by: null` instead of the quote creator; its history row still falls back to the creator.
- fix(#1782): sending a quote resolves the public link's verification method (ADR 0006), so a quote created or duplicated by hand follows the clinic's "no verification" setting and asks a patient without a phone for the birth date. A manual code already set by staff is kept.
- feat(#1875): contributes a provider to the global record search (`budget/search.py`).
- fix(#1830): a GDPR erasure of the patient's email clears `recipient_email` from the quote send history (`budget_history`), which `GET /budgets/{id}/history` returned after the erasure, quotes never signed included. The signer's email on signed quotes is still retained; the `budget` coverage row reports `erased` when nothing signed keeps an email and names both copies when one does.
- fix(security): the signer name and signature image are escaped in the quote PDF, and PDFs render through `app.core.pdf_render`, which only loads `data:` images.
- feat(#1703): cleaner quote PDF. Noto Sans first in the font stack (the image has no Helvetica/Arial, so Latin text fell back to the CJK face with no real bold); header with legal name and tax ID; patient/professional/date/valid-until band; tooth and discount columns only when used; totals no longer collide with the validity box; side-by-side signatures; page counter in the footer; user text escaped. Name, address, phone, email and logo follow the document letterhead when set (`app.core.pdf_letterhead`).
- feat(#1698): `create_from_plan_snapshot`, `_on_treatment_added_to_plan`, and `_on_sync_requested` honor `quantity` from plan item snapshots (defaulting to `1`) and update draft quote line quantities when a linked plan item's instalment count changes.
- feat(#1688): set browser tab titles for `/budgets` (`Quotes · DentalPin` / `Presupuestos · DentalPin`) and `/budgets/[id]` (budget number, falling back to the section title while loading).
- fix(#1567): the quote PDF strikes a line total only when the global discount lowers it, like the budget page and the public quote page. A line with only its own discount printed the same amount twice, once struck through.
- fix(#1542): the list's payment (Cobro) filter also forwards search, validity and date range to `/payments/filters/budgets-by-status`, so they narrow the id set before its 1000-id cap too. The list's filter conditions live in `BudgetService.list_filter_conditions`, which payments reuses, so both endpoints apply the same rules.
- fix(#1487): the list's payment (Cobro) filter forwards the Status and Professional filters to `/payments/filters/budgets-by-status`, so they narrow the id set before its 1000-id cap instead of after it.
- fix(#1279): automatic quote reminders go out at 09:00 on each clinic's own clock. The job ran once a day at 09:00 on the scheduler's clock (UTC in the Docker image), so a clinic in Mexico City messaged its patients at 03:00. It now runs hourly and handles a clinic when its local hour is 9, like the copilot digest. A quote past its `valid_until` that the nightly expiry has not swept yet gets no reminder.
- feat(i18n): Chinese (zh-CN) quote PDF labels and status text, with a CJK font fallback.

- fix(#1372): the quote search splits the query into terms and every term must match the budget number or the patient's first or last name, so "Last First" finds the patient too, as in the patient list. It matched `first_name || ' ' || last_name` as one string, so only "First Last" worked.
- fix(#1376): the budget list's Professional filter matches the typed text against name and email in the fetcher; it used to send `?q=` to `/auth/professionals`, which ignores it, so every professional was always listed.
- fix(#1420): a quote the patient accepts on the public link publishes `budget.accepted` with `accepted_by: null` (was the quote creator's id), so the activity journal records no staff actor. `accepted_via` stays `remote_link`; the budget history still names the creator, as the public reject does. `BudgetWorkflowService.accept_budget` takes `accepted_by=None`.
- feat(#1329): Persian (`fa`) labels for the quote PDF, printed right to left through the shared `RTL_LOCALES` list.

- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix: a quote created without `valid_from` starts on the clinic's day, not the server's UTC day.
- fix(#1245): the quote search: a typed `%` or `_` now matches literally, as in payments (#1033). `%` used to list every row, and `ana_lopez` also matched `ana.lopez`.
- fix(#1276): a stored `null` (or invalid) `budget_expiry_days` falls back to the 30-day default instead of failing quote creation, resend and duplicate.
- fix(#1241): a percentage line or global discount above 100 is refused (422, or 400 for a partial update against the stored type/value) instead of giving a negative total; the global discount input caps at 100 for percentages.
- fix(#1235): the add-item modal's "Line total" preview now uses the backend line arithmetic: the catalog item's VAT is included and an absolute discount is capped at the line subtotal, so it no longer shows the net amount or a negative total.
- fix(#1221): "New budget" opened from the patient card preselects that patient (`?patient_id=`) instead of starting with an empty selector. If the patient can't be loaded the selector stays empty, and a patient picked meanwhile is kept.
- fix(#1180): quote PDF dates (created, valid from/until, signed at, footer) follow the PDF locale through the shared `app.core.pdf_locales` helpers; es/en keep dd/mm/yyyy.
- fix(#1175): the signature card's signed-at time uses the UI language instead of English for every non-Spanish locale.

- fix(#1115): automatic reminders fire once 7 and once 14 clinic days after the budget was sent (latest `sent` history entry), instead of every 5-6 days counted from `valid_from`; `budget.reminder_sent` carries `automatic`.
- fix(#1113): resend and duplicate give the new draft a validity window from today (clinic default days) instead of copying the source's `valid_until`.

- fix(#918): the budget list's date filter selects budgets by the clinic's calendar day (`clinic_day_range`). It compared `created_at` with naive midnights, read as UTC, so a budget created in the evening in a UTC-6 clinic was filed under the next day.
- Audit authenticated budget PDF previews and downloads, including signed PDFs. (#903).

- Remove the unused `AcceptInClinicModal` component; budget detail retains its existing inline acceptance form.
- fix: persist the document fingerprint at budget acceptance using the clinic's timezone and currency, and reserve space below the signature block for the repeated PDF footer.

- refactor(#876): share the handwritten signature canvas between the public budget page and the in-clinic acceptance modal.

- fix(#828): "Download PDF" and the signed PDF download saved the file as `….pdf_` on Windows. The filename regex kept the closing quote of `filename="….pdf"`, and the browser replaced the `"` with `_`.

- fix(#779): the public link's expiry (`meta`, detail, `verify_public_access`), the resend draft's `valid_from` and the number's year now use the clinic's day (`clinic_today_for`). They read the server's UTC day, so from 18:00 in a UTC-6 clinic a quote on its last valid day already answered "expired".

- fix(#774): send, accept (staff, in-clinic and the public link), reject, cancel and renegotiate now lock the budget row and re-read its status before checking the transition. Two accepts at the same moment both passed the check on the unlocked copy: two signatures on one budget and `budget.accepted` published twice. The second request now waits and gets the normal "cannot … from status" answer.

- fix(#770): two budgets created at the same moment in one clinic answered 500 (`uq_budget_clinic_number_version`). `BudgetNumberService.generate_number` was `max()+1` with no lock; it now takes a per-clinic transaction advisory lock first, so allocations serialise until commit.

- fix(#759): only an unlinked draft quote can be deleted now; anything
  else answers 409. Deleting a sent or accepted plan quote hid it while
  the plan kept pointing at it, locked by a quote nobody could open, and
  re-confirming the plan relinked the deleted row. The re-confirm lookup
  in `create_from_plan_snapshot` now skips deleted rows, so plans already
  in that state recover. The list shows the delete button on drafts only.

- fix(#743): removing a draft budget's global discount, expiry date or
  notes did not remove them -- the save answered 200 and the discount
  stayed applied. The edit form sent cleared fields as `undefined`
  (dropped from the JSON), and `update_budget` skipped every `None`
  anyway. The form now sends `null`, and `update_budget` stores an
  explicit `null` on the nullable header columns
  (`_CLEARABLE_BUDGET_FIELDS`, mirroring the lines'
  `_CLEARABLE_ITEM_FIELDS`). An omitted key is still left untouched.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix: date-only fields (`YYYY-MM-DD`) are parsed as local midnight
  (`parseDateOnly`, host `utils/wallClock.ts`) instead of `new Date(s)`, which
  is UTC midnight and rendered every such date one day early in zones behind
  UTC — all of the Americas.
- fix(#718): "today" is the clinic's calendar date, not the server's (UTC):
  the `expired` list filter, the expiry check, `valid_from` on plan-generated
  and duplicated quotes, and the reminder cron's milestone dates (now
  computed per clinic).
- fix(#705): the quote PDF footer printed `00:00` on every document —
  `date.today().strftime("%d/%m/%Y %H:%M")`, the same line #204 fixed in
  `billing/pdf.py` — and the signed-quote audit line rendered
  `BudgetSignature.signed_at` (a `timestamptz`, so UTC) directly, so a
  patient who signed at 01:15 in Madrid read "23:15" next to their
  signature. Both, plus the quote date, now go through
  `ZoneInfo(clinic.timezone)` like billing does.
- fix(#701): `SignatureCreate.signed_by_email` is capped at the column
  length (`VARCHAR(255)`) instead of 500-ing on the INSERT.
- fix(#699): the budgets list could not label a pre-selected professional
  filter — `professionalResolver` read `GET /api/v1/auth/users/{id}`,
  which does not exist (the users router has PUT/DELETE for an id, and
  GET only as a list). It now resolves the name from
  `GET /api/v1/auth/professionals`, the endpoint the same page already
  reads under the same permission.
- fix: the `budget.get_budget` agent tool failed on every budget that has
  a line item. It read `BudgetItem.description`, a column that does not
  exist — the line's name lives on its catalog item — so the copilot got
  `ok=False` with a raw `AttributeError` string instead of the quote. The
  existing tool test used an empty draft budget, which is the one case
  that never reaches the serialisation branch. Now resolved through the
  shared `catalog_name()` helper, like the PDF does, and the test carries
  a real line.

- fix: resending a terminal budget twice returned 500. `clone_to_new_draft`
  took the new version from the row it was cloning (`version + 1`) while
  `BudgetService.duplicate_budget` took it from `max(version)`, so the
  second resend landed on a version that already existed and hit
  `uq_budget_clinic_number_version` — with the INSERT statement in the
  response body. The same thing happened on a single resend of an older
  terminal version once a newer one existed. Both paths now share
  `BudgetService.next_version`, and the resend route maps a losing
  concurrent insert to 409 instead of 500. Found by a generated-request
  sweep of the write surface.

- feat(#657): owns the `budget` GDPR erasure coverage scope
  (`get_erasure_contributors()`). Signed quotes are retained so the
  signature stays bound to its document hash (Art. 17(3)(e)). The only
  patient contact copied here is `BudgetSignature.signed_by_email`, so a
  phone- or identity-only erasure now reports `not_applicable` instead of
  the blanket `retained` `gdpr` used to hardcode.

- fix: `PUT /budgets/{id}` now returns the linked `treatment_plan`, like
  `GET`. The detail page replaces its budget with the PUT response, so after
  editing a plan-linked quote it dropped the "lines are managed by the plan"
  notice and showed add/remove controls until a reload.
- feat(i18n): Hindi (`hi`) locale: Hindi quote PDF labels.
- fix(security): `assigned_professional_id` is now validated as a
  professional member of the budget's clinic, on create and on update.
  It was a bare FK to `users`, so a caller could name any user id: an
  unknown one failed as a `ForeignKeyViolation` (a 500 for a bad
  request) and one belonging to **another clinic** was stored and then
  rendered back with that user's name. The check mirrors
  `treatment_plan._validate_professional_in_clinic`, whose docstring
  already names the threat; `agenda` does the same inline. The create
  route also gained the `ValueError` → 400 mapping the update route
  already had.
- fix: the PUT response carried the new `assigned_professional_id` with a
  stale `assigned_professional` object (null, or the previously assigned
  doctor), because the post-update reload hit the identity map with the
  relationship already loaded. The relationship is expired when the FK
  changes.

- fix(#539): `GET /public/budgets/{token}/meta` no longer discloses
  patient identity or budget contents before the knowledge factor; it
  answers with routing state plus the clinic fields the page needs
  (name, contacts, locale, currency), and the welcome greeting is the
  generic title. The old clinic-scoped patient-name lookup is gone
  with the removed query.
- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- fix(#531): the verify permanent lockout stays budget-wide on purpose
  (10 retained failures lock the token), and the staff `unlock-public`
  recovery path is now documented in ADR 0006; unlocking also drops
  the failed-attempt rows so the recovery is not one-shot, and writes
  a `BudgetHistory` entry for the unlock itself.
- fix(#538): `BUDGET_PUBLIC_SECRET_KEY` is hard-required in production
  (missing, blank, short, or whitespace-padded values refuse to boot;
  dev-only fallback otherwise).
- feat(#540): public accept/reject decisions are logged to
  `BudgetAccessLog` with `success=True` (so they do not count towards
  the lockout), like the signed-PDF download.
- feat(i18n): Telugu (`te`) quote PDF labels.
- feat(#509): the quote PDF for `pt-BR` reuses the `pt` labels.

- fix(#522): the "today" and "in N days" markers on the budget list, and the
  `valid_from` default on the new-budget form, read the UTC day instead of
  the local one. Now use `toISODate`.

- fix(#485): the quote PDF renders its own labels in all ten host
  locales instead of falling back to English (or Spanish for `es`);
  Arabic mirrors the document (`dir="rtl"`) and table headers use
  logical alignment so they stay above their own column.

- feat(#232): sidebar entry grouped under the Financials header (`nav.section` "financials").
- fix(#441): `GET /budgets/{id}/pdf`, `/pdf/signed` and `/pdf/preview` accept every UI locale instead of `es|en` only — a de/hu/fr/pt/pl/it/ta/ar UI got a 422 on "Download PDF". Labels fall back to English; amounts and dates use the locale's separators. The locale list now lives in `app/core/pdf_locales.py`, shared with billing.

- fix: the discount-type selects (item modal and global discount in the budget detail page) crashed on open — reka-ui rejects `''` as an item value (`A <ComboboxItem /> must have a value prop that is not an empty string`), which left the modal half-unmounted (`Cannot read properties of null (reading 'parentNode')`). The 'no discount' option now uses `null`.

- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).

- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- feat(#287): `send_method` accepts `whatsapp` (router/workflow/tools; legacy `send_email` kept); the send modal offers a button per configured manual channel; the public-link wa.me button is secondary ('Open in WhatsApp'); the reminder cron's clinics query no longer references the never-created `clinics.deleted_at` column (it raised on every tick).

- fix(#101): a failed signature fetch no longer renders as 'not signed' — fetchSignature only nulls on a real 404 and the card shows an error state with Retry.

- feat(#207): the in-clinic accept/reject signature modal prefills "Signed by" with the patient's name and email while the relation is *patient*; changing the relation clears it.

- fix(#203): the back link on budget detail/new rendered the raw key `actions.back` when arriving from the patient page — the key never existed in any locale; use `common.back` ("Volver").

- fix(#181): `_recalculate_totals` prorates the global discount per line (`pricing.allocate_global_discount`) and charges VAT on the discounted base, so the quote's `total_discount`/`total_tax` match the invoice built from it (`total` unchanged). New `pricing.net_line_total` + `items[].net_line_total` on the detail response; quote detail, public page and PDF show the net price with the gross struck through and the global share labelled.
- fix(#176): adding/removing lines on a quote linked to a treatment plan is refused (409 `PlanOwnsLinesError`); lines are managed from the plan. The detail page hides the add/remove actions and points at the plan.
- feat(#177): new `budget.new.form` slot on `/budgets/new` (`ctx = { patient }`).
- refactor: `service.lookup_linked_plan` is the single raw-SQL plan reverse-lookup (was duplicated in `workflow.py` and the detail endpoint).
- fix(#184): type-check clean — item helpers on the detail page accept the readonly item view.
- feat(#184): `BudgetListResponse` exposes `plan_number_snapshot` so patient-side lists can show the plan link without importing treatment_plan.
- fix(#183): the three plan-sync handlers are transactional (ADR 0019); a failed mirror now fails the request instead of leaving the quote out of sync with the plan.
- fix(#183): `budget.superseded` is published before commit like every other event — the treatment_plan handler shares the session, so the FK to the new budget row resolves. Removes the documented "sole deviation from the publish-before-commit pattern".
- chore: drop `BudgetService.on_treatment_performed`, a no-op placeholder subscribed to `odontogram.treatment.performed`.
- feat(events): `budget.accepted` payload now carries `items[]` with a
  per-line ex-tax `net_amount` (line discount + prorated global
  discount) so `treatment_plan` can reprice sessions from the snapshot
  (issue #167). New `pricing.allocate_global_discount` /
  `net_line_amount` are the single proration formula; `BudgetDetailResponse`
  exposes `items[].global_discount_share` for the invoice wizard.

- fix(items): `PUT /budgets/{id}/items/{item_id}` now honours an explicit
  `null` on nullable fields (`discount_type`, `discount_value`,
  `tooth_number`, `surfaces`, `notes`) — clearing a line discount was
  silently ignored and totals stayed wrong. `null` on NOT NULL fields is
  still ignored.

- fix(workflow): plan ↔ budget lifecycle desync (issue #162).
  `cancel_budget` now publishes `budget.cancelled` (with `plan_id`) so a
  directly-cancelled quote reopens its pending plan instead of leaving it
  stranded; `POST /budgets/{id}/resend` now publishes `budget.superseded`
  (after commit — see gotcha in CLAUDE.md) so the plan's `budget_id`
  follows the new version, refreshes `plan_status_snapshot` from the live
  plan, and rejects non-terminal budgets with 400. The
  `create_from_plan_snapshot` idempotency check now treats rejected and
  expired budgets as terminal (not just cancelled), so re-confirming a
  reactivated plan produces a fresh quote.

- feat(ui): "Resend" button on the budget detail page — clones a
  rejected/expired/cancelled budget to a new draft version and navigates
  to it. Removed the orphan `RenegotiateBudgetModal.vue` (never imported).

- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- fix(ui): surface the API error instead of a generic toast, across the
  detail page, the item modal, the new-budget page and the list (delete,
  PDF). `catch {}` discarded the server's message, so any failure read as
  "Error" with no way to tell what went wrong. Reported by users who saw
  *Error* on *Mark as sent* / *Send email* / *Accept quote* when the real
  cause was an empty budget or a patient without email. `downloadPDFAt`
  also stops throwing a hardcoded English string and reads the response
  body instead.

- refactor(scheduler): declare the budget cron jobs (`expire_budgets`,
  `send_budget_reminders`, `purge_budget_access_logs`) via
  `get_scheduled_jobs()` instead of being imported by name in
  `app/core/scheduler.py`.

- feat(agents): expose `tools.py` for the copilot agentic layer —
  `list_budgets`, `get_budget` (READ), `send_budget` (DESTRUCTIVE; emails
  the patient). Thin wrappers over `BudgetService`/`BudgetWorkflowService`;
  clinic-scoped; RBAC via existing `budget.read`/`budget.write`.

- feat(service): ``create_budget`` now accepts an optional pre-set
  ``budget_number`` in the ``data`` dict; absent/``None`` falls back
  to ``BudgetNumberService.generate_number`` as before. Used by the
  migration importer to preserve historic Gesdén ``Presu.NumPresu``
  values instead of renumbering decades-old presupuestos into the
  current year.
- refactor(useBudgets): dedup the ``toListItem`` builder (2 sites → 1 helper).
- refactor(types): drop the ``as unknown as Record<string, unknown>`` cast pattern (8 sites) now that ``useApi`` accepts ``object`` payloads.
- refactor(perms): migrate hardcoded ``can('budget.{write,admin}')`` strings on the budget list and detail pages to ``PERMISSIONS.budget.*``.
- perf(cron): ``expire_budgets`` and ``send_budget_reminders`` now
  process clinics concurrently behind an ``asyncio.Semaphore(5)``
  instead of serially. A slow clinic no longer delays the rest of
  the cycle, so a heavy multi-clinic install keeps hitting its
  scheduled windows.
- chore(events): all publishers in this module now ``await
  event_bus.publish(...)`` — bus is async-first as of core sprint 3.
- perf(budgets-list): switch to direct ``COUNT(Budget.id)`` over the
  shared filter set; the previous ``select_from(query.subquery())``
  pattern materialised joined patient/creator data just to count.
- perf(pdf): ``BudgetPDFService.generate_pdf`` is now ``async`` and
  offloads the WeasyPrint render to ``asyncio.to_thread`` so the
  event loop keeps serving other requests while a budget PDF
  renders. All call sites updated.
- docs(user-manual): reescribir pantallas con guía operativa (ES + EN).

### Added (lists redesign, 2026-05-14)

- `GET /api/v1/budget/budgets` accepts new params: `budget_ids[]`,
  `assigned_professional_id`, `valid_until_before`, `valid_until_after`,
  `sort=field:dir` (whitelist: `created_at`, `valid_until`, `total`,
  `status`, `budget_number`).
- New slots exposed on the /budgets list page: `budget.list.filter`
  (toolbar) and `budget.list.row.payments` (per-row cell). Payments
  module registers fillers for the "Cobro" multi-select chip and
  the collected/pending mini-progress bar — no cross-module imports.
- List page rewritten on `DataListLayout` + `FilterBar` +
  `useListQuery`. Card view <md, URL-synced filters, sort dropdown,
  filters for status, professional autocomplete, validity preset,
  date range, and payment status (cross-module via slot).

- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).

### Added (signed PDF, 2026-04-28)

- Signed-PDF generation: ``BudgetPDFService.generate_pdf`` now
  accepts an optional ``BudgetSignature``. When provided, the PDF
  embeds the captured PNG plus an audit footer (signed_by,
  signed_at, signature_method, document_hash).
- ``BudgetWorkflowService.accept_budget`` renders the signed PDF
  immediately after creating the signature and persists the SHA-
  256 of those bytes on ``BudgetSignature.document_hash`` —
  tamper detection for any future re-render.
- Staff endpoints:
  - ``GET /api/v1/budget/budgets/{id}/pdf/signed`` — 404 when no
    signature exists, otherwise the signed PDF (``Cache-Control:
    private, no-store``).
  - ``GET /api/v1/budget/budgets/{id}/signature`` — signature
    metadata (no raw PNG payload) via the new
    ``SignatureMetaResponse`` schema.
- Public endpoint:
  - ``GET /api/v1/budget/public/budgets/{token}/pdf/signed`` —
    cookie-protected (same per-token JWT cookie as the rest of
    the public flow), 404 when not yet accepted, rate-limited to
    10/minute per token, audit row appended to
    ``BudgetAccessLog`` with ``method_attempted=
    "download_signed_pdf"`` and ``success=True`` (so it never
    contributes to the lockout counter).
- Frontend:
  - Staff: new ``BudgetSignatureCard.vue`` mounted on the budget
    detail page when ``status ∈ {accepted, completed}``. Shows
    signed_by / signed_at / method / relationship / hash and a
    "Download signed PDF" button. Backed by
    ``useBudgets().fetchSignature`` + ``downloadSignedPDF``.
  - Public: download button on the ``already_accepted`` state of
    ``/p/budget/<token>``. On 401 (cookie expired) the page
    shows the verify form again and retries the download once
    the patient re-verifies.
- i18n: ``budget.signature.{signedAt, methodLabel,
  relationshipLabel, documentHash, hashHint, downloadSignedPdf,
  downloadError, notSigned, method.{drawn,clickAccept,external}}``
  and ``budget.public.download.{signedPdf, notSigned, error,
  reauthIntro}`` in ES + EN.

### Removed (2026-04-29)

- ``BudgetWorkflowService.complete_budget`` + ``POST /budgets/{id}/complete``
  endpoint + the "Marcar completado" button. The transition
  ``accepted → completed`` was a bookkeeping flag with no auto-
  trigger and no real consumer (the documented ``budget.completed``
  event was never actually published). Use invoice paid / fully
  invoiced as the financial-closure signal instead. The
  ``InvoiceService.on_budget_completed`` handler in billing is
  also removed.
- Frontend: ``completeBudget`` action and ``canComplete`` helper
  in ``useBudgets``; the ``budget.actions.complete`` and
  ``budget.messages.completed`` i18n keys.

### Added (patient view, 2026-04-29 — PR3)

- Patient-facing public budget view at ``/p/budget/<token>``
  (frontend route allowlisted in ``auth.global.ts``).
- New ``public`` Nuxt layout — clinic header, mobile-first content,
  no app sidebar.
- ``usePublicBudget`` composable wrapping the six public endpoints
  with ``credentials: 'include'`` so the HttpOnly cookie session
  flows through.
- ``BudgetVerifyForm`` component renders the right input per
  ``meta.method`` (phone_last4 / dob / manual_code) and surfaces
  the error states (invalid, locked, rate_limited, expired).
- Page state machine: cold (locked / expired / already-decided) →
  verify form → budget detail with three CTAs (accept with
  optional signature, reject with reason, "I have questions" /
  request changes).
- i18n strings for the whole patient flow under
  ``budget.public.*`` in ES + EN.

### Added (frontend, 2026-04-29 — PR2)

- Workflow modals (`components/clinical/modals/`):
  `RenegotiateBudgetModal`, `AcceptInClinicModal`,
  `SetPublicCodeModal`. The accept-in-clinic modal includes an
  optional canvas signature pad (PNG-encoded).
- Settings area `/settings/budgets/{,expiry,reminders,public-link}`
  with a new `useBudgetSettings` composable wired to
  `GET / PATCH /api/v1/auth/clinic/settings/budget` (admin-only).
- New i18n strings for the budget workflow + settings copy.

### Added (plan/budget workflow rework, 2026-04-29 — PR1)

- Acceptance / rejection metadata: `accepted_via`, `rejection_reason`,
  `rejection_note` columns. `accept_budget` accepts an
  `accepted_via` argument (`remote_link` / `in_clinic` / `manual`).
- Public-link 2-factor auth (ADR 0006): new columns `public_token`
  (UUID, unique), `public_auth_method`, `public_auth_secret_hash`,
  `public_locked_at`, `viewed_at`, `last_reminder_sent_at`.
- New table `budget_access_logs` for verification audit + rate
  limit + lockout.
- Plan denormalization columns `plan_number_snapshot` /
  `plan_status_snapshot` so endpoints in this module render plan
  context without importing `treatment_plan` ORM models.
- Workflow methods: `cancel_for_renegotiation`, `mark_viewed`,
  `send_reminder`, `set_public_code`, `unlock_public`,
  `clone_to_new_draft`, `resolve_public_auth_method`,
  `verify_public_access`. `BudgetService.create_from_plan_snapshot`
  builds the draft budget when a plan is confirmed (idempotent).
- Six public endpoints under `/api/v1/public/budgets/{token}/`:
  `meta`, `verify`, `GET /`, `accept`, `reject`, `request-changes`.
  Cookie session (HS256, scoped to token, TTL 30min) signed with
  `BUDGET_PUBLIC_SECRET_KEY`.
- Six authenticated endpoints: `renegotiate`, `accept-in-clinic`,
  `resend`, `send-reminder`, `set-public-code`, `unlock-public`.
- Granular permissions `budget.{renegotiate,accept_in_clinic}`.
- New events with snapshot payloads: `budget.expired`,
  `budget.renegotiated`, `budget.viewed`, `budget.reminder_sent`.
  `budget.rejected` now also published with snapshot.
- Cron jobs (`backend/app/modules/budget/tasks.py`):
  `expire_budgets` (daily 02:00), `send_budget_reminders` (daily
  09:00), `purge_budget_access_logs` (daily 04:00, 90-day retention).
- `manifest.depends` now declares `odontogram` to match the existing
  `budget_items.treatment_id` FK.

### Refactored — module isolation (ADR 0003)

- Removed cross-module ORM imports from event handlers
  (`__init__.py`) and `router.py`. Snapshot-based event payloads
  carry the data needed; the budget detail endpoint reads the
  linked plan via raw SQL.
- `budget` no longer imports `app.modules.treatment_plan` or
  `app.modules.odontogram` at runtime.

## 0.1.0 — initial

- Budget creation + versioning + signature workflow.
- PDF generation.
- Events emitted: `budget.sent`, `budget.accepted`.
- Bidirectional sync with `treatment_plan` via events.
