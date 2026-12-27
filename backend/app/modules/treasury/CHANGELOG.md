# Changelog — treasury

## Unreleased

- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#1731): the page's amount inputs (transfer, correction, opening balance) read `1.250` / `1,250` as 1250 instead of sending `1.250`, which the API stored as 1.25; mixed separators take the last one as the decimal point (`1,234.50` → 1234.50). Same rule as the expenses CSV import.
- fix(#1642): the Transfer and Correct dialog buttons show a spinner and ignore clicks while their POST runs (in-flight guard in `doTransfer` / `doCorrect`), so a double click no longer books the movement twice; a successful transfer clears accounts, amount and memo.
- fix(#1483): the statement showed only the newest 100 movements with no way to reach older ones. `GET /accounts/{id}/entries` takes `offset` (ordered by `at`, `created_at`, `id`, so pages never split ties) and the page has a "Load older movements" button that appends the next 100, skipping a row already shown.
- fix(#1365): `PATCH /accounts/{id}` answers 422 for an explicit `null` on `name`/`is_active` (`NotNull[...]`); the 409 "name already exists" is raised only for `uq_treasury_accounts_clinic_name`, other integrity errors are no longer relabelled.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- feat(i18n): Hindi (`hi`) locale for the module's frontend layer.

- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- Follow-up: fold `tre_0002_created_by` + `tre_0003_entry_guards`
  back into `tre_0001` (single-release module, agreed on #463);
  dev DBs that applied them must re-stamp the branch.
- Follow-up round 2: Correct modal labels the memo as required
  (`correctMemo`, per locale); new accounts accept an opening
  balance; accounts deactivate/reactivate from the statement header
  (PATCH `is_active`, reversible).
- Follow-up: Correct button stays disabled until the memo is filled
  (memo is required there); header buttons wrap on narrow screens;
  transfer selects show placeholders; `normAmount` parses full
  Spanish amounts (`1.234,50` → `1234.50`).
- Maintainer round 4: `fail()` reads the API `message` envelope via
  `errorDetail()`; nav self-places under `financials`; events.md +
  CLAUDE.md document `treasury.transferred` / `treasury.corrected`
  (DELETE is 409, not cascade); POST /transfers answers 201;
  future-dated movements are 422; transfer selects list active
  accounts only; amounts accept `25,50`; statement rows show date +
  signed out-legs; negative balances render red (warning, never block).
- `created_by` on every entry (nullable column, folded into
  `tre_0001`) + `treasury.transferred` / `treasury.corrected` events;
  accounts with ledger entries refuse DELETE with 409 (deactivate
  instead); table-level kind/amount guards (folded into `tre_0001`);
  decimal edges are 422.
- Round 2: single-query balances (no N+1), single error toast
  (`errorToast: false`), transfers/corrections refuse deactivated
  accounts (422), naive datetimes are clinic-local wall clock.

- Initial module: cash/bank accounts, paired transfers, manual
  corrections with required memos, derived balances, treasury page.
  Later (own design): payment/expense auto-posting, overdraft guards.
- Fix composable import depth in `pages/treasury/index.vue` (`../` →
  `../../`, TS2307 in CI frontend-typecheck) and stamp real
  `last_verified_commit` in the en/es screen docs.
