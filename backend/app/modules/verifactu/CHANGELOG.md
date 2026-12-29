# Changelog — verifactu module

## Unreleased

- fix(#1790): `regenerate_record` (and `POST /queue/retry-all` / `can_edit_billing_party`) refuses to rewrite a rejected record when later records already chain off its `huella` or the clinic's chain head has moved past it, preventing hash-chain corruption while still allowing regeneration of chain-head rejected records.
- fix(#1987): the invoice list shows one Verifactu severity chip alongside the problems-only shortcut.
- fix(#1903): the rejected-invoice alert shows "Edit customer data" only with `billing.write` and "Fix my fiscal data" only with `admin.clinic.read` + `admin.clinic.write`, otherwise a line saying an administrator has to change the clinic's fiscal data; the AEAT queue's `edit_clinic` link has the same gate. Dentists, assistants and receptionists landed on a locked settings page, and hygienists got "Access denied" on save.
- fix(#1810): the invoice panel drops the previous invoice's live record when the invoice changes, so a draft opened after a rejected invoice no longer shows that invoice's rejected banner, and Regenerate and retry no longer posts the other invoice's record id.
- fix(#1789): when a resend is answered with error 3000 (duplicate) and AEAT reports the stored record as `Correcta` or `AceptadaConErrores`, the record becomes accepted. It was marked rejected, which blocked issuing every new invoice, after an answer lost to a timeout. The message for 3000 says the invoice is already registered instead of describing a broken hash chain.
- fix(#1627): the 400 € cap on invoices without recipient NIF applies also when Verifactu is disabled or not configured (RD 1619/2012, art. 4). Credit notes stay exempt.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1269): the global rejected banner polls `/health` only with `verifactu.settings.read`, the invoice panel fetches `/records` only with `verifactu.records.read`, its Regenerate button needs `verifactu.queue.manage` and its NIF check runs only with `verifactu.settings.read`, so dentists, receptionists, hygienists and assistants no longer get an "Access denied" toast.
- fix(#1278): the daily certificate-expiry email throttle window is 20 h instead of 24 h, so cron start jitter (and the 23 h day of a DST change) no longer skips about half of all days.
- fix(#1175): the producer settings page shows the declaration signing time in the UI language; the printed declaration stays Spanish.

- fix(#1049): a credit note without NIF is R5 (R1 without Destinatarios is rejected and blocked issuing), and regenerating a credit note keeps `FacturasRectificadas`.

- fix(#877): leave historical invoices outside the live chain and omit the VeriFactu QR from their PDFs.

- fix(#838): the certificate upload form declares `method="post"`, so a submit before the page has hydrated can't put the certificate password in the URL.
- fix(#768): the row locks in the settings (chain head) now re-read the locked row (`populate_existing`). A `SELECT … FOR UPDATE` on a row already in the session returned the cached instance with its pre-lock values: `validate_before_issue` loads the settings first, so two issues on different series could chain two records off the same `huella`.

- fix(#732): the settings error alert's close button did nothing. It listened for `@close`, which Nuxt UI v4 `UAlert` never emits; it now handles `@update:open`.

- fix: the fiscal-ledger filters work again. Both `USelect`s bound `:options` (a Nuxt UI v3 prop that v4 ignores) and modelled "no filter" as `undefined`, so the dropdowns rendered empty and every change was a no-op; they now use `:items` with an explicit `all` sentinel mapped to no query parameter, and a filter change resets pagination to page 1. The `records.all` label ships in all ten locales.
- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix: fiscal amounts round half **away from zero**, the way PostgreSQL rounds the `NUMERIC(_, 2)` columns they come from. `hook._format_amount` and `hash_chain._format_amount` were using the `Decimal` default (`ROUND_HALF_EVEN`), which turns 9.085 into 9.08 where `invoices.total` holds 9.09 — a one-cent gap between the libro fiscal and the invoice, inside a hash chain that cannot be rewritten once AEAT accepts it. The live issue path reloads the invoice in a fresh session, so the values reaching the hook were already rounded and nothing was mis-declared; the new `tests/modules/verifactu/test_amount_rounding.py` pins the rounding itself so that stays true regardless of call order. Same mode the other fiscal builders (`sdi_it`, `nav_online`, `sistema_ts`, `india_gst`) already pass explicitly.

- test(#552): branch-scoped uninstall round-trip test (heads, branch downgrade, reinstall).

- feat(#46): the test-to-prod promotion check resolves flag-aware
  (`RBAC_FROM_DB` on: custom roles and per-clinic overrides apply).

- feat(#334): Hungarian (hu) locale for the module's frontend layer.

- feat(i18n): Arabic (ar) locale for the module's frontend layer.
- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).


- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- feat(#131): German (de) locale for the module's frontend layer.

- feat(#144, #132): Polish (pl) and Italian (it) locales for the module's frontend layer.
- fix(#91): the billing hook is registered from `on_activate()` (every boot the module is installed, never while it isn't); the three APScheduler jobs are declared via `get_scheduled_jobs()` instead of being added from `install()` (they used to vanish on the next restart); `verifactu.record.rejected` is subscribed via `get_event_handlers()`. `tasks.register_jobs/unregister_jobs/register_event_handlers` removed.
- fix(#184): type-check clean — toasts/badges/alerts use Nuxt UI v4 semantic colours (`red/green/amber/blue/gray` were rendering uncoloured), `VatClassification` codes are typed once in `useVerifactu` and shared with the VAT-mapping page, the invoice slot's local `errorMessage` computed no longer shadows the `errorMessage()` util it calls, sibling composable imports are relative.
- docs(#183): `on_invoice_paid` documented as own-session/payload-only (ADR 0019).
- i18n: add Tamil locale (`ta.json`) with full UI coverage.

- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- i18n: add Portuguese locale (`pt.json`) with full UI coverage.

- i18n: add French locale (`fr.json`) with full UI coverage.

- fix(frontend): the queue tabs (Pendientes/Rechazadas/Fallos) rendered
  the same unfiltered list — `listQueue` passed `{ params }`, which
  `useApi` dropped. Switched to the new `useApi` `query` option so the
  `?state=` filter is actually sent (audit S5, #95).

- refactor(perms): migrate hardcoded ``can('verifactu.{settings.read, settings.configure, queue.manage, records.read, environment.promote}')`` strings across the settings pages, queue, ``InvoiceVerifactuSlot`` and ``RejectedGlobalBanner`` to the typed ``PERMISSIONS.verifactu.*`` (new entries in the host permissions config).
- refactor(errors): switch ``catch (e: any)`` to ``catch (e: unknown)`` across ``producer`` / ``queue`` / ``vat-mapping`` / ``certificate`` / settings index / ``InvoiceVerifactuSlot`` and route messages through the shared ``errorMessage`` / ``errorStatus`` helpers.
- chore(migrations): isolate ``vfy_0001`` from the main upgrade
  chain — ``down_revision`` switches from ``tp_0002`` to ``0001``
  (core init) and a new ``depends_on="bil_0001"`` enforces the
  cross-module dependency on the ``invoices`` table declaratively.
  Verifactu is ``removable=True``; with this in place
  ``alembic downgrade verifactu@base`` walks only verifactu
  revisions during uninstall, no other branches affected. The
  ``branch_labels=("verifactu",)`` was already in place.
- perf(records-list): ``/verifactu/records`` counts directly via
  ``COUNT(VerifactuRecord.id)`` instead of materialising the filter
  query as a subquery.
- **AEAT badge en lista y ficha de factura.** Pill `AEAT` con icono +
  color (verde/azul/ámbar/rojo) inyectado vía nuevos slots de billing
  (`invoice.list.row.meta`, `invoice.detail.header.meta`). Tooltip
  con estado completo + mensaje AEAT si rechazada. Renderiza nada
  para clínicas no-ES.
- **Filtro Verifactu en toolbar de lista** (`invoice.list.toolbar.filters`).
  Multi-select con 4 opciones (`Aceptadas / Con avisos / Pendientes /
  Rechazadas`) + chip atajo "Solo problemas" que preselecciona
  rechazadas + con avisos. Counter en el botón cuando hay activas.
- **`compliance_data['ES'].severity`** — nuevo campo derivado escrito
  por verifactu cada vez que toca el registro. Vocabulario genérico
  (`ok|warning|pending|error`) que el filtro de billing entiende sin
  conocer Veri*Factu. Helper puro `services/severity.py::severity_for()`
  mapea state + AEAT error code → severity (incluye lógica
  failed_transient: -2 / >=1000 → error, resto → pending).
- **Mirror extendido** en `submission_queue`. Antes solo se mirroreaba
  `accepted` / `accepted_with_errors` / `rejected` a
  `Invoice.compliance_data`. Ahora también `failed_validation` y
  `failed_transient` para que el badge muestre la verdad sin extra
  fetch.
- **Backfill** `backend/scripts/backfill_verifactu_severity.py` —
  script one-shot que rellena `severity` para invoices anteriores al
  sprint sin tocar las que ya lo tienen.

- **Subsanación con datos modificados** (canon AEAT). The retry
  endpoint now defaults to regenerating the XML + huella from current
  Clinic + Invoice + Settings data and re-queueing as
  `Subsanacion=S` + `RechazoPrevio=X` per RD 1007/2023 + Orden
  HAC/1177/2024. Previously it only re-sent the stored XML verbatim,
  which left rejections un-fixable by data corrections.
- **`POST /verifactu/queue/retry-all`** — bulk regenerate every
  `rejected` record for a clinic in one call (capped at 200). Use
  case: clinic activates Verifactu with mistyped NIF and 50 invoices
  reject at once; admin fixes the NIF and resolves all of them with
  one click.
- **`PATCH /api/v1/billing/invoices/{id}/billing-party`** (added in
  the billing module). Lets the user fix `billing_name` /
  `billing_tax_id` / `billing_address` on an issued invoice when the
  Verifactu hook reports the latest fiscal record is in
  `rejected` / `failed_validation`. Runs `regenerate_record` in the
  same transaction so a single click resolves the rejection.
  Optimistic-lock via `expected_updated_at` echoes Invoice.updated_at.
- **Issue blocker.** `validate_before_issue` now returns 422 when any
  Verifactu record is `rejected` / `failed_validation` for the clinic,
  preventing new invoices from being issued until the existing
  rejection is resubsanated. Guarantees the rejected record stays as
  chain head so regenerate never has to re-sign downstream records.
  `failed_transient` (network) does NOT block — it is retried by the
  worker automatically.
- **Audit trail** for art. 8 RD 1007/2023. New table
  `verifactu_record_attempts` (migration `vfy_0006`) stores the
  pre-regeneration XML + huella + AEAT response of every record that
  is regenerated, so the original rejected payload is preserved for
  auditing even after Subsanación overwrites the parent row. Exposed
  via `GET /verifactu/records/{id}/attempts`.
- **Tagged friendly errors.** `error_messages.friendly_error()` now
  returns `{message, field, suggested_cta}` so the queue and invoice
  UIs render targeted CTAs ("Edit my fiscal data" vs "Edit customer
  data") based on which AEAT validation tripped (4116 emisor vs
  4117/4140 destinatario, etc.).
- **Rejected → email alert.** Submission queue publishes
  `verifactu.record.rejected` after committing the rejection.
  `tasks.py` subscribes and emails clinic admins (template
  `verifactu_record_rejected`) with a personalised CTA. Throttled per
  clinic to one email per 30 min via new column
  `verifactu_settings.last_rejected_alert_at` (migration `vfy_0006`)
  to avoid flooding when a systemic issue rejects 50 records at once.
- **Spanish NIF validator** (`services/nif_validator.py`) — DNI / NIE /
  CIF mod-23 + control digit. Surfaced as advisory warning via
  `GET /verifactu/nif-check?value=X` (on-blur in the frontend); does
  NOT block save / issue.
- **`Invoice.pdf_stale` flag** (billing migration `bil_0002`) flipped
  to `True` after `regenerate_record` so the invoice page can show a
  "PDF outdated, download again" badge — the embedded QR is computed
  from a huella that no longer matches what AEAT will accept.
- **Submission queue mirrors rejected state** into
  `Invoice.compliance_data['ES']['state']` + `error_code` +
  `error_message` so the invoice page renders the rejection banner
  without an extra round-trip.
- **Frontend.** Queue page renames the action button to "Regenerar y
  reenviar" for rejected rows, adds a "Regenerar todos" bulk action,
  shows the per-attempt history modal, and renders a CTA chip ("Edit
  clinic", "Edit customer", "Review lines") computed from the AEAT
  error code. Invoice page renders a red banner with the same two
  CTAs + a modal for editing billing party. Global app banner
  (registered through `app.banners` slot) shows persistently in the
  layout when `rejected_count > 0`.
- Fix: missing i18n keys `verifactu.producer.fields.*` (name, nif,
  idSistema, version + their hints) caused raw keys to render in the
  producer wizard. Added in ES and EN locales.
- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).
- Stuck-record reaper: APScheduler job (5 min) demotes records stuck
  in `state=sending` for >10 min back to `pending`, so a worker
  crash mid-batch is recovered automatically.
- Curated Spanish AEAT error map (`services/error_messages.py`):
  queue UI surfaces friendly messages for the most common codes
  (103, 1100, 1103, 1142, 1237, 4101, 4102, 4109, 4128, 4153 plus
  sentinels -1 / -2). Raw AEAT description still shown via
  `<details>` for forensics.
- Daily certificate-expiry alert: APScheduler `CronTrigger(hour=8)`
  emails clinic admins when an active cert expires in ≤30 days.
  Reuses `app.core.email.email_service`; throttled per cert to 1
  email batch per 24 h via new
  `verifactu_certificates.last_expiry_alert_at` column
  (migration `vfy_0005`).
- New permission `verifactu.environment.promote` separately gates
  promotion of test → prod on top of `settings.configure`. Default-
  granted only to `admin`.
- Hook now also exports a country-agnostic `compliance_qr_png_b64`
  key (alongside `verifactu_qr_png_b64`) so `billing.pdf` renders
  the QR without knowing about Spain specifically.
- `uninstall()` now also calls `unregister_jobs()` to remove every
  Verifactu APScheduler job from the host scheduler.

## 0.1.0 — initial

- AEAT Veri\*Factu submissions with chained SHA-256 hash.
- Per-clinic FNMT certificate, encrypted at rest.
- Producer wizard with declaración responsable signature.
- Test vs prod toggle with admin confirmation.
- Auto-install disabled; `removable=True` with retention guard.
- Subscribes to `invoice.paid`. Hooks into `invoice.issued` via
  `BillingComplianceHook` (synchronous, not event-bus, due to
  chained-hash invariant).
