# Changelog — reports module

## Unreleased

- fix(#1318): `SchedulingReportService.get_cabinet_utilization` sums duration only for completed appointments, matching `get_hours_by_professional` so cancelled and no-show appointments no longer inflate cabinet utilization hours.
- feat(#1818): add `/reports/reassign-performer` and the admin-only default grant `reports.production.reassign_performer`. Review earned rows and confirm up to 200 corrections in a single transaction, including suggestions for different professionals.
- fix(#1936): dashboard drill-downs keep what was clicked. A "Collections over time" point opens `/payments` for that day and a payment-method slice opens `/payments?method=` with the dashboard period (both count every payment; the billing report counts only invoice-imputed money). The Cash collected, Aging, New patients and Appointment funnel tiles forward the period as `?date_from=&date_to=`, which the billing, budgets and scheduling reports now read on open (`composables/reportPeriod.ts`).
- fix(#1944): the Budgets report "By professional" card (`/reports/budgets/by-professional`) groups on `Budget.assigned_professional_id`, the field the budget list filter uses, instead of `created_by`; quotes with no assigned professional form one row with `professional_id` and `professional_name` null, labelled "Unassigned" on the page.
- fix(#1835): read production from the earned ledger and authorize it with a dedicated, grantable report permission.
- feat(#1835): sort production entries by date, patient or amount within each professional, including CSV and print.
- feat(#1835): add the clinic-admin production-by-professional report with earned ledger detail, subtotals, CSV and print.
- fix(#1844): reuse billing's single `open_receivables` and `overdue_invoice_conditions` definitions so fully credited invoices drop out of `overdue_count`, `get_overdue_invoices` and `get_overdue_totals`, partially credited ones carry only their net remainder, and `get_patient_summary` avoids double-subtracting credit notes on `balance_pending`.
- fix(#1756): the Budgets report "By status" card labels `sent` quotes through `budget.status.sent`; it showed the raw value `sent` in every language. `getBudgetStatusLabel` is typed over `BudgetStatus`, so a missing status fails typecheck.
- fix(#1638): "Top treatments" (`/reports/budgets/by-treatment`) sums each line at `budget.pricing.net_line_total` (after the line discount and its share of the quote's global discount), so the column adds up to `Budget.total` like the summary and by-status cards. It summed `line_total`, the line before the global discount.
- fix(#1640): the patient billing summary's `total_budgeted` and `total_discount` count each quote number once, at its latest live (not deleted) version. A quote rejected as v1 and accepted as v2 after a resend, or duplicated into a new version, was summed once per version. `work_in_progress` / `work_completed` are unchanged (per accepted version); the budget report still counts every version.
- fix(#1561): the home Overdue tile and panel refetch on every mount instead of only while the shared `useHomeReports` state is empty (the `onActivated` refresh never ran: no `<KeepAlive>`), so a payment recorded elsewhere shows when you come back to Home. Cached rows stay on screen while it loads; both widgets share one request.
- fix(#1030): billing summary `total_paid` and `get_by_payment_method` count each invoice link at what it brought to the invoice (`billing.service.imputed_link_amounts`): a link the bridge sized over a refund its payment already had counts net of that refund. A refund made after the link still is not netted (gross on purpose).
- fix(#1501): `GET /reports/billing/overdue` returns `total` and `total_balance_due` over every overdue invoice next to the capped rows (`get_overdue_totals`). The home Overdue tile and the billing report's overdue badge use them instead of the length and sum of the 200-row list, and the list says when it shows only the oldest rows.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1313): billing summary `total_paid` counts on `Payment.payment_date`, the collection day `get_by_payment_method` and the payments reports use, instead of the imputation link's `created_at`. A backdated payment (or an advance swept into an invoice on issue day) landed on a different day in the two cards of `/reports/billing`.
- fix(#1317): the dashboard "Cash collected" chart shows its empty state when no day had payments or refunds, now that the trend lists empty days as zero.
- fix(#1312): billing summary `total_pending` reads the aging buckets' open receivables (no credit notes, each invoice netted with its own credit notes) minus payments. An issued credit note on a paid invoice was summed as a negative balance and cancelled other patients' unpaid invoices.
- fix(#1314): the per-professional quote acceptance rate (`/reports/budgets/by-professional`) uses the summary card's accepted / (accepted + rejected) formula; it divided by every quote created, drafts included. Both share `_acceptance_rate`.
- fix(#1316): first visits ("New patients") skip no-show appointments like `/reports/patients/visits`; both share one visit status set.
- fix(#1201): the aging buckets (`/reports/billing/aging`, its CSV and the copilot `financial_report` tool) use billing's `open_receivable_conditions`, so an issued credit note no longer shows as a negative outstanding document stuck in 90+; each open invoice is netted with its live credit notes (a fully credited invoice drops out, a partly credited one carries the rest).
- fix(#1090): the billing summary's `overdue_count` and the overdue invoice list use billing's `overdue_invoice_conditions`, so an issued credit note no longer counts as overdue.

- fix(#942): the productivity and visit-frequency reports cut `Appointment.start_time` on the clinic's days, including the "seen before" bound. They compared the instant with bare dates, i.e. UTC midnights.
- fix(#941): the budget report (summary, by professional, by treatment, by status) cuts `Budget.created_at` on the clinic's days. It compared the instant with bare dates, i.e. UTC midnights.
- fix(#933): the appointment lifecycle analytics (waiting times, punctuality, duration, funnel) select the period on the clinic's days. The shared filter used the UTC date of `start_time`.
- fix(#932): the scheduling report (summary, first visits, hours by professional, cabinet utilization) cuts the period on the clinic's days, and the day-of-week breakdown uses the clinic's weekday. It used the UTC date and weekday, so a Monday-evening appointment in a UTC-6 clinic counted as Tuesday.

- fix(#919): the billing summary's `total_paid` cuts `InvoicePayment.created_at` on the clinic's calendar days, like `total_invoiced` does with the local `issue_date`. It used UTC midnights, so an evening payment in a UTC-6 clinic counted on the next day.

- fix(#877): keep historical invoice totals on their original dates and exclude the invoices from collections, overdue lists and aging.

- fix(#689): the numbering-gaps report groups sequentials by the invoice's `fiscal_year` (the year its number was drawn in) instead of the year the draft was created, so one year's counter can no longer fill another year's gap.

- fix: date-only fields (`YYYY-MM-DD`) are parsed as local midnight
  (`parseDateOnly`, host `utils/wallClock.ts`) instead of `new Date(s)`, which
  is UTC midnight and rendered every such date one day early in zones behind
  UTC — all of the Americas.
- fix(#718): overdue counts/lists, aging buckets and patient ages are computed
  against the clinic's calendar date instead of the server's (UTC).
- docs: the reports user manual (en + es) described the dashboard as extended through the `reports.categories` slot, which the page stopped rendering when it moved to native drill-down chips. Rewritten to describe what the page does, and `last_verified_commit` bumped in both locales.
- fix(#690): receivables are net of refunds again. `get_summary`'s
  `total_pending` and `get_overdue_invoices`' per-row `balance_due` summed
  `invoice_payments.amount` raw, so a refunded payment kept reducing what the
  clinic was owed: a fully refunded invoice reported `0` outstanding on the
  manager dashboard and sat in the overdue list with nothing to chase, while
  the invoice page and the patient tab both showed it unpaid. Both now go
  through `compute_paid_summaries_for_invoices`, the helper
  `billing/CLAUDE.md` names as the only paid arithmetic and the one
  `get_patient_summary` already used (#178). `total_paid` is unchanged — it
  is the gross "cobrado via factura" fiscal axis on purpose, and a test now
  pins that too so the pair cannot be "fixed" into two inconsistent
  balances.

- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- fix(#611): report CSVs run every cell through `csv_cell`. Professional
  names and address areas reach those rows from user data, and a value
  starting with `=`, `+`, `-` or `@` is executed by Excel/LibreOffice on
  open. Decimal totals and counts are untouched — the guard is
  type-aware.
- fix(#610): the operational report's `plan_pipeline` counted soft-deleted
  treatment plans. `TreatmentPlan` carries `deleted_at` and the owning
  module filters it on every read; this aggregate did not, so a deleted
  plan went on being reported as work in progress. The sibling billing
  report already applies the same filter in twelve places.

- fix(#522): the billing, budgets and scheduling report pages, the home
  dashboard snapshot and the week-glance panel all built their ranges from
  local midnights and sent them as UTC, so every clinic east of UTC saw a
  window shifted one day back — "This month" starting on the last day of the
  previous month, "Last year" missing 31 December. Now use `toISODate`.

- feat(#232): sidebar entry grouped under the Practice header (`nav.section` "practice").
- feat(#230): patient-stats + operational families. `GET
  /patients/demographics` (age bands, gender, area with explicit
  unknowns), `/patients/visits` (new-vs-returning + frequency) and
  `/operational/productivity` (completed per professional/cabinet +
  plan pipeline), all with `?format=csv`; `patient_stats_report` +
  `operational_report` copilot tools; manual index en+es.
- feat(#230): financial family (reports v0.2.0). `GET
  /billing/aging` (outstanding buckets 0-30/31-60/61-90/90+, invoice
  axis only) + `GET /billing/issued-trend` (monthly issued totals),
  both with `?format=csv`; new `reports.financial.read` (+ reserved
  `patient_stats.read`/`operational.read` with the approved role
  mapping); `financial_report` copilot tool (invoice axis only);
  invoice-aging + issued-trend sections on `/reports/billing` (the
  dashboard receivables card keeps its earned-paid definition);
  off-books guard test pins the family source to the invoice
  axis.
- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).
- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- fix(#101): report dashboards render an error banner with Retry on fetch failure instead of 0 € / empty charts (shared fetch-failed flag across the 24 fetchers + dashboard snapshot).

- fix(#242): patient billing KPI "Trabajo completado" is no longer permanently 0. The `completed` budget status was removed in 2026-04, so `get_patient_summary` now derives `work_completed` from **fully invoiced** accepted quotes (every line's `invoiced_quantity` ≥ `quantity`), and `work_in_progress` becomes the complement (accepted, not yet fully invoiced) so the two KPIs partition the accepted total.
- fix(#201): dashboard week-glance no longer shows `↘ NaN%` on a fresh clinic — `delta()` coerces its operands (the API sends monetary fields as decimal strings, so the `!prev` guard never fired for `"0.00"`) and treats a non-finite percentage as no-delta.

- feat(#181): `get_patient_summary` returns `total_discount` (Σ line + global discounts on the patient's budgets).
- fix(#184): type-check clean — sibling composable imports are relative (the `~/` form resolved to the host for vue-tsc and made half the page implicitly `any`), ISO dates via `.slice(0, 10)`, budget status badge colour is `UiColor`.
- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- feat(agents): expose `tools.py` — `billing_report`,
  `top_clients_by_billing`, `scheduling_report` (all READ). Off-books:
  the billing tools are **invoice-axis only** (gross invoiced; never
  paid/pending/overdue). Adds `BillingReportService.top_clients_by_billing`.
  Issue #81 P0 batch.

- ux(dashboard): drill-down chips moved from the page footer up to a horizontal nav row right under the header, so detail pages stay one tap away. The legacy `reports.categories` slot is no longer rendered (size mismatch with the new compact chips); the "Cobros" chip is hardcoded since `payments` is already in `manifest.depends`. The slot stays registered for backwards compat but is dormant — future contributions should target `reports.dashboard.widgets`.
- feat(dashboard): rewrite `/reports` index from a 3-card nav into an integrated manager dashboard. Hero KPIs (caja cobrada, saldo a favor, producción, top forma de pago), charts (cobros en el periodo, producción por doctor), operational tiles (pacientes nuevos, no-show, ticket medio cobrado) and aging-receivables. Mobile-first responsive grid, sticky date-range filter with URL persistence, per-card loading skeletons, point-in-time snapshot badge on filter-immune tiles, and a new `reports.dashboard.widgets` slot for third-party widget injection. Detail pages preserved as drilldown. Zero new backend endpoints: consumes existing `/payments/reports/*` and `/reports/scheduling/*` over HTTP, no cross-module service imports.
- fix(i18n): ``useReports.getPaymentMethodLabel`` was calling the non-existent ``invoice.paymentMethods.*`` i18n key and rendering the raw key as fallback; now uses the shared ``paymentMethodLabel`` util reading the canonical ``invoice.payments.methods.*`` path.
- safety(billing-overdue): ``GET /reports/billing/overdue`` accepts a
  ``limit`` query parameter (default 200, max 1000) and the service
  enforces it. Previously the endpoint returned every overdue
  invoice for a clinic, which scaled with years of unpaid balance.
- docs(user-manual): reescribir pantallas con guía operativa (ES + EN).
- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).

## 0.1.0 — initial

- Billing, budget, and scheduling report families.
- Read-only across the business modules.
