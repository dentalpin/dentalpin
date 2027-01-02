# payments — CHANGELOG

## Unreleased

- fix(#2013): Check patient and clinic ownership on every budget allocation. Reject new manual allocations and increases on closed quotes while allowing existing amounts to stay or decrease.

- fix(#1840): `on_treatment_deleted` refuses direct odontogram deletion (409) when the treatment has session earned entries (`source_session_id IS NOT NULL`); standalone NULL-session rows continue to be un-booked in the same transaction (#896).

- fix: Show translated payment methods in the patient ledger timeline.
- refactor: `record_payment` validates the patient in the service (`Patient not found`, 422 over REST). Archived patients can still pay.
- feat(#1818): lock and correct a single session entry in `LedgerService.reassign_session_performer` and publish `payments.session_performer_changed` in the same transaction.
- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#1915): Payment list searches ignore case and accents in patient names.
- feat(#1963): Handle `treatment_plan.plan_deleted` in the same transaction, removing only the approved session entries for the patient and clinic.
- fix(#1774): GET /reports/refunds is registered before GET /{payment_id}/refunds; the per-payment route matched first and answered 422 for "reports".
- feat(#1818): lock the standalone earned entry on `odontogram.treatment.performer_changed` and update its professional in the same transaction. Session entries and amounts are preserved.

- fix(#1905): `BudgetPaymentsCard` rounds the pending amount to cents and the shared `CollectAmountModal` prefills and compares amounts in cents. `total - collected` was passed as a float (120.3 − 100.1 = 20.200000000000003), so Collect prefilled `20.200000000000003` and typing the pending 20.20 said "pending after 0,00 €" instead of fully settled (or an excess of 0,00 €). The stored payment was already rounded; frontend only.
- feat(#1835): expose a production report action on the payments report through the reports module slot.
- feat: the patient name on `/payments` (desktop table and mobile cards) is a link to `/patients/{id}?tab=administration&adminMode=payments`, shown only with `patients.read`; frontend only.
- fix: `POST /summary/by-patients` returns a new `credit` per patient (`max(0, net paid − performed work)`, the patient card's figure) and the patients list shows it next to the name. It showed `on_account_balance` (gross on-account allocations), so a patient whose money was already used by performed work or applied to an invoice appeared with credit. `on_account_balance` itself is unchanged.
- feat(#1875): contributes a provider to the global record search (`payments/search.py`).
- feat(#1688): set browser tab title for `/payments` (`Payments · DentalPin` / `Cobros · DentalPin`).
- fix(#1542): `GET /filters/budgets-by-status` takes the budget list's `search`, `expired`, `valid_until_before`, `valid_until_after`, `date_from` and `date_to` (same meaning as `GET /budget/budgets`, via `BudgetService.list_filter_conditions`) and narrows the set by them before the 1000-id cap. The budget list applied them only after intersecting with the capped set, so with more than 1000 budgets of a payment status an older matching quote went missing.
- fix(#1487): `GET /filters/budgets-by-status` takes an optional repeatable `budget_status` (the budget's workflow status) and narrows the set by it before the 1000-id cap, like `patient_id` / `assigned_professional_id`. The budget list intersected the capped set with its Status filter afterwards, so with more than 1000 unpaid budgets (drafts included) older accepted quotes went missing.
- fix(#1030): "collected on a budget" (`/summary/by-budgets`, `/filters/budgets-by-status`, `total_collected_for_budget`, `BudgetPaymentsCard`) and `on_account_balance` (ledger, `/summary/by-patients`) are net of refunds. One helper, `net_allocations`, gives every allocation its proportional share of its payment's refunds in cents (the running-total split billing uses, #1315); `GET /budgets/{id}/allocations` returns it as `refunded`. They summed the gross `PaymentAllocation.amount`, so a fully refunded 1000 quote payment still showed paid and a refunded 500 advance still showed 500 on account.
- fix(#1459): `GET /filters/budgets-by-status` works out each budget's payment status in SQL and applies the 1000-id cap to the matching budgets. It capped the newest 1001 budgets before classifying them, so older paid or partial budgets were left out with `truncated=false`.
- fix(#1372): the payment search splits the query into terms and every term must match the patient's first or last name or the reference, so "Last First" finds the patient too, as in the patient list. It matched `first_name || ' ' || last_name` as one string, so only "First Last" worked.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1334): the NULL-session earned row (`odontogram.treatment.performed`) books the accepted budget line's ex-tax amount (line + prorated global discount) when an `accepted` budget has a line for the treatment, instead of the catalog `unit_price`. A discounted plan item performed on the odontogram booked the undiscounted price (500 instead of 400 at 20 % off), while completing it in the plan booked 400.
- fix(#1317): `GET /reports/trends` returns every day/week/month/year bucket of the range, empty ones as zero, so charts place points at their dates; a range over 3660 buckets answers 422.
- fix: a payment created without `payment_date` is dated on the clinic's day. The schema defaulted it with `date.today`, the server's (UTC) day, so a payment recorded in the evening west of UTC (or the morning east of it) was dated a day off.
- fix(#1230): the record-payment modal ignores a second submit while the first `POST /payments` is pending. Enter on the form bypassed the disabled footer button, so a second Enter (or key-repeat) booked the payment twice.
- fix(#1183): the copilot `record_payment` tool now applies the REST allocation checks (budget needs `target_id`, on-account forbids it, allocations must sum to the amount) and refuses a bad call before touching the database.
- fix(#1152): earned rows from completed treatment-plan sessions now carry the completing user as `professional_id` (payload key `completed_by`), so Payments → By professional credits them. Rows booked earlier keep `professional_id = NULL`; no backfill.

- fix(#1033): `GET /payments` takes `search` (patient name / reference) and a repeated `method`, applied in SQL before pagination; the list page sends them instead of filtering the current page in the browser.

- fix(#989): payment, allocation and refund amounts (REST and the `record_payment` tool) accept at most two decimals (422 otherwise). A sub-cent value passed the sum check and was rounded per column, so 50.005 + 50.005 stored 100.02 of allocations against a 100.01 payment. The client rounds the amounts it computes (budget collection split, pending-charges total) to cents, so float noise like `20.200000000000003` is never sent.

- fix(#939): the patient ledger anchors a payment entry at the clinic's midnight on its `payment_date`. It used UTC midnight, which is the evening before in zones behind UTC, so the Pagos panel showed every payment a day early.
- fix(#938): aging receivables ages a patient by the oldest earned entry their net payments don't cover (FIFO, as pending charges does), in clinic days. It used the oldest entry overall, so a patient who owed only last week's treatment showed as 90+ days overdue.

- fix(#909): `summary`, `refunds_report`, `trends` and `by_professional` cut refunds and earned revenue on the clinic's calendar days (`clinic_day_range`), like `payment_date`. They used UTC midnights, so a refund at 20:00 in a UTC-6 clinic was missing from that day's report and counted on the next day (or month).
- fix(#896): a treatment that is deleted, or set back from performed, loses its NULL-session earned row. The patient was left owing its price in the ledger and in pending charges. Per-session rows stay.

- fix(#891): the NULL-session earned row (`odontogram.treatment.performed`) books the price minus what the treatment's sessions already booked. Performing a sessioned treatment on the odontogram after a session was completed booked that session twice (an 800 crown earned 1000).

- fix(#779): aging-receivable buckets count days from the clinic's day, not the server's UTC day.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix: date-only fields (`YYYY-MM-DD`) are parsed as local midnight
  (`parseDateOnly`, host `utils/wallClock.ts`) instead of `new Date(s)`, which
  is UTC midnight and rendered every such date one day early in zones behind
  UTC — all of the Americas.
- fix: the patient ledger's row menu offered **View detail**, a link to
  `/payments/{id}` — a page no layer has, so it opened the 404 screen. The
  item and its `rowMenu.detail` key are gone; the trigger's aria-label is
  now `common.actions`, and a row whose role can neither reassign nor
  refund no longer shows an empty menu.
- docs: the `reports.categories` row in CLAUDE.md said the card renders on `/reports`; it has not since the dashboard moved to native drill-down chips (reports/CHANGELOG.md). Marked dormant, with the successor slot named. No code change — the chip itself is hardcoded by `reports` and still appears.

- feat(i18n): Hindi (`hi`) locale for the module's frontend layer.
- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- fix(#522): the payments report mixed two date frames. `new Date("YYYY-MM-DD")`
  is UTC midnight per spec while `setDate` and `toLocaleDateString` read local
  fields, so the previous-period range and the trend chart's bucket labels
  could land a day out. Date-only strings now parse through one local
  `parseDateOnly`, days are counted with `setDate` rather than millisecond
  arithmetic (DST-safe), and output goes through `toISODate`.

- fix(#506): the payment modal separates *recording* a payment that already
  happened from *collecting* one now. The manual methods and the gateway rails
  sat in one flat row under one label, so nothing said that picking `upi`
  writes a record while picking a gateway starts a collection. The second
  group does not render when no gateway module is installed.

- feat(#270): `/payments` honors `?patient_id=` on mount (preselects
  the patient filter) so sibling modules can deep-link collection
  (orthodontics "Collect installment").
- fix(#470 review): `PaymentCreateModal`'s default/"today" date now
  reads `clinicToday()` (clinic-local calendar date) instead of the
  browser's UTC date — matches the same clinic-local booking the
  gateway confirmation path now uses for `payment_date`.
- feat(#232): sidebar entry grouped under the Financials header (`nav.section` "financials").
- fix(#365): the two post-merge follow-ups from #370 — two *concurrent* `record_payment` calls with one `idempotency_key` no longer 500 on the unique index (savepoint + `IntegrityError` → the loser adopts the winner's row), and the shared `CollectAmountModal` (budget / invoice collect flows) offers `upi` / `netbanking` behind the same IN gate; `useClinicCountry()` moved to the host so host and layer components share one gate.

- feat(#365): payment-gateway prerequisites — `upi` + `netbanking` methods (IN-gated chip in the create modal, labels in all 9 locales); four `payments.*` extension slots (`collect.actions`, `list.row.meta`, `ledger.row.meta`, `detail.sections`) rendering nothing by default; `idempotency_key` on `record_payment` / `POST /payments` / the agent tool with a per-clinic partial unique index (`pay_0005`). The IN gate also covers the list's method filter (`useClinicCountry`), and the refund modal always offers the source payment's method.

- feat(#263): `payments.create.methods` slot — a gateway module (e.g. `razorpay`) adds its own method chips to `PaymentCreateModal` and, on submit, receives the validated form in its own hand-off panel (`created`/`back` contract). The modal itself never learns about provider waiting/expiry states. `payments.list.row.meta` `ctx` now also carries `clinic` for provider country gating, and the desktop row renders it too (it used to exist only in the mobile card).

- fix(#126): ledger treatment names had a bare es → en fallback — items named only in other locales degraded to nothing; now resolved through the shared `app.core.i18n_names.catalog_name` chain with an any-non-empty catch-all.

- feat(#334): Hungarian (hu) locale for the module's frontend layer.

- feat(i18n): Arabic (ar) locale for the module's frontend layer.
- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).


- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- fix(#101): /reports/payments gets the same failed-fetch error banner; an error state is no longer mistakable for an empty period.

- feat(#207): "Collect payment" shortcut in the post-appointment follow-up dialog — opens the shared payment modal for the visit's patient.
- feat(#131): German (de) locale for the module's frontend layer.
- feat(#144, #132): Polish (pl) and Italian (it) locales for the module's frontend layer.

- fix(#180): payments recorded before #178 on a budget-linked invoice
  were labeled `on_account` instead of `budget`, so the quote's
  "Budget payments" total missed them even though the invoice was
  correctly paid. `backend/scripts/backfill_on_account_budget_target.py`
  relabels the affected rows — run once with `--apply` after
  upgrading (dry-run by default, safe to re-run).

- fix(#179): `/payments` → New payment's patient field was a plain
  text input bound to `patient_id` (a UUID) with a "Search patient…"
  placeholder that didn't actually search — typing a name posted an
  invalid `patient_id` and the modal showed a generic error.
  `PaymentCreateModal` now uses `PatientVisualSelector`, same as New
  quote/New invoice/New appointment. Switching the selected patient
  also resets the "Apply to" destination back to on-account, so a
  budget chosen for a previous patient can't silently carry over.
- fix(#183): the earned-ledger handlers are transactional (ADR 0019). Revenue is booked in the same transaction as the treatment; a failed request no longer leaves an orphan `PatientEarnedEntry` (there is no FK to `treatments` to catch one).
- fix(#178): `payment.allocated` and `payment.refunded` are published
  transactionally (`db=db`, ADR 0019) so billing mirrors budget
  allocations onto invoices and recomputes status inside the same
  transaction. `record_payment(context=...)` echoes an opaque dict into
  the allocated payload; payload also carries `patient_id`/`actor_id`
  (`refunded_by` on refund). Frontend: "Destino" select
  (`AllocationTargetSelect`) replaces the raw budget UUID field in
  `PaymentCreateModal` and explains that on-account money is unlinked;
  ledger row menu gains "Asignar a presupuesto…" (`PaymentReallocateModal`
  over `/reallocate`). `reallocate_payment` no longer double-deletes
  allocation rows (delete-orphan warning).

- i18n: add Tamil locale (`ta.json`) with full UI coverage.

- fix(earned): repair + guard against double-booked treatments
  (`pay_0004`). Deletes NULL-session earned rows duplicating
  per-session rows (the multi-session double charge), dedupes replayed
  NULL rows, and adds partial unique index
  `uq_earned_treatment_null_session` — plain unique constraints treat
  NULLs as distinct, so the NULL path was never idempotent. The upsert
  now uses bare `ON CONFLICT DO NOTHING` to cover both keys.

- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- i18n: add Portuguese locale (`pt.json`) with full UI coverage.

- i18n: add French locale (`fr.json`) with full UI coverage.

- fix(security): lock the payment row `FOR UPDATE` before the refund
  cap check (audit S3/C1, #97). Two concurrent refunds could both read
  `already_refunded` before either inserted, letting Σrefund exceed
  `payment.amount` and driving `net_paid` negative. The row lock
  serializes them so the cap holds.

- feat(agents): two new copilot tools — `record_payment` (WRITE, wraps
  `workflow.record_payment`, allocation-sum errors surfaced structurally)
  and `patient_payment_history` (READ, collection axis only: drops
  `total_earned`/`patient_credit`/`clinic_receivable` from the ledger).

- feat(agents): expose `tools.py` — `payments_summary`,
  `collections_by_method` (READ). Off-books: **collection-axis only**
  (gross collected/refunded; never receivable/credit/pending). Issue #81
  P0 batch.

- chore(migration ``pay_0003``): drop the ``ck_earned_amount_nonneg``
  check on ``patient_earned_entries``. Migration imports need to land
  Gesdén's ``Nota Económica`` credit-note rows (negative
  ``TtosMed.Importe``) so the patient ledger reconciles with the
  source's running total. Event-driven publishers still emit
  non-negative amounts in normal operation.
- feat(earned-per-session): ``PatientEarnedEntry`` gains
  ``source_session_id`` + ``description`` and is now keyed on
  ``(treatment_id, source_session_id)`` so multi-session treatments
  produce one row per session. Replaced the ``treatment_plan
  .treatment_completed`` subscription with
  ``treatment_plan.item_session_completed`` (handler
  ``on_session_completed``). Migration ``pay_0002`` adds the column,
  best-effort backfills ``source_session_id`` from
  ``planned_treatment_item_sessions`` when the module is installed, and
  swaps the unique index.
- feat(pending-charges): new ``GET /payments/patients/{id}/pending-charges``
  returns the FIFO-virtual list of earned entries not yet covered by
  net payments. ``PatientPaymentsPanel`` renders a "Pendiente de
  cobrar" card at the top of the patient ``Pagos`` tab so reception
  can collect when the patient leaves the box, with the amount
  pre-filled in ``PaymentCreateModal``.
- refactor(perms): migrate hardcoded ``can('payments.record.{write,refund,read}')`` strings in the payments list, ``PatientPaymentsPanel`` and ``BudgetPaymentsCard`` to ``PERMISSIONS.payments.*`` (new entries in the host permissions config).
- docs(user-manual): reescribir pantalla /payments e index del módulo (ES + EN).

### Changed (reports dashboard redesign, 2026-05-17)

- `/reports/payments` reescrito con calm-design: hero KPIs (cobrado
  neto + sparkline + delta vs periodo anterior, pendiente con mini
  bars por bucket de antigüedad), KPIs secundarios con sparkline,
  tendencia full-width (consume por primera vez
  `GET /reports/trends`), donut por método, top profesionales,
  aging detail y devoluciones por motivo. Toda interacción dispara
  drill-down a `/payments` (o `/patients` para aging) con el rango
  preservado por query string. Sin dependencias nuevas: viz
  resuelta con SVG en `frontend/app/components/charts/*`
  (`Sparkline`, `BarRow`, `DonutChart`, `TrendAreaChart`), genéricos
  y reusables por cualquier módulo. Mantiene el invariante
  off-books (sin cruces paid↔invoiced).
- `FilterDateRange` con presets reemplaza los `UInput type=date`
  crudos; `useCurrency` reemplaza el `Intl.NumberFormat` inline y
  el fallback hardcoded a `'EUR'`.
- i18n del módulo: nuevas keys bajo `payments.reports.*`
  (granularity, hero, trend, empty, drilldown, bucket, refresh,
  hints) en ES y EN.

### Added (lists redesign, 2026-05-14)

- `POST /api/v1/payments/summary/by-budgets` — bulk per-budget
  collected/pending/payment_status (cap 100 ids). Off-books safe.
- `POST /api/v1/payments/summary/by-patients` — bulk per-patient
  total_paid/debt/on_account (cap 100 ids). Off-books safe.
- `GET  /api/v1/payments/filters/budgets-by-status` — clinic-wide
  budget id set by payment status (cap 1000 ids, `truncated` flag).
- `GET  /api/v1/payments/filters/patients-with-debt` — clinic-wide
  patient id set with debt ≥ min_debt (cap 1000 ids).
- New slot fillers registered: `patients.list.row.financial`,
  `patients.list.filter`, `budget.list.row.payments`,
  `budget.list.filter`. Enables /patients debt column + "Con deuda"
  filter and /budgets payment-progress column + "Cobro" filter
  without violating module isolation.
- `GET /api/v1/payments` accepts new params: `has_refunds`,
  `has_unallocated`, `amount_min`, `amount_max`, `sort=field:dir`
  (whitelist: `payment_date`, `amount`, `created_at`).
- `/payments` UI rewritten on top of `DataListLayout` + `FilterBar`
  + `useListQuery`. Chips for method, date range with presets,
  paciente como autocomplete (sustituye al campo UUID).
- Initial module skeleton (issue #53).
- Models: `Payment`, `PaymentAllocation`, `Refund`, `PatientEarnedEntry`, `PaymentHistory`.
- Workflow: `record_payment`, `reallocate_payment`, `refund_payment`.
- Read services: `PaymentService`, `PaymentReadService`, `LedgerService`, `PaymentReportsService`.
- Endpoints under `/api/v1/payments/` covering CRUD, refunds, ledger, per-budget allocations, and reports (summary, by-method, by-professional, aging-receivables, refunds, trends).
- Events emitted: `payment.recorded`, `payment.allocated`, `payment.refunded`.
- Events consumed: `odontogram.treatment.performed`, `treatment_plan.treatment_completed` → upsert into `patient_earned_entries`.
- Migration `pay_0001_initial` on the `payments` branch (chains after `bud_0003`).
- `BudgetPaymentsCard` redesign compacto: resumen `Cobrado / Total` con barra de progreso, estado de pendiente en una línea, historial con icono de método + fecha relativa, único CTA "Cobrar" en el header (oculto cuando saldado). Mueve la tarjeta al top del sidebar del detalle de presupuesto (antes caía al fondo del grid).
- `AllocationResponse` ahora expone `method` (del pago padre) — aditivo, sin queries nuevas (ya estaba joinedloaded).
- `BudgetCollectModal` usa `useCurrency().format` en lugar de un `Intl.NumberFormat` inline; prop `currency` retirado (era vestigial).
- `PatientPaymentsPanel` registrado en el slot `patient.detail.administracion.payments` (host: módulo `patients`). Surfacing del ledger del paciente (banner deuda/crédito, KPIs `total_paid` / `clinic_receivable` / `on_account_balance`, sidebar con saldo a favor y último pago, timeline cronológico con menú overflow por pago para reembolsar) dentro del tab Administración de la ficha. Consume `GET /payments/patients/{id}/ledger` ya existente; sin endpoints nuevos.
- `RefundConfirmModal` — formulario corto (importe, método, motivo, nota) usado desde el menú overflow del timeline para `POST /payments/{id}/refunds`.
