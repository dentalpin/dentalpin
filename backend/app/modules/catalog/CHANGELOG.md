# Changelog — catalog module

## Unreleased

- fix(#1915): Search localized treatment names and internal codes without case or accent differences in both catalog queries.
- fix(#1932): Settings → Catalog lists treatments whose category was deleted (deactivated) in their own group, "Treatments in deleted categories". `groupedItems` only built groups from the active categories and dropped the rest, so those treatments, still active and offered in every picker, could not be edited, moved or deactivated there. Inactive categories loaded by the categories modal no longer show as groups either.
- fix(#1938): the treatment modal fills the name field through the same es/en fallback as the list. It read `names[locale]` only, and the seed ships names in es/en/fr/hi/ta/te, so in any other UI language an existing treatment opened with an empty name and Save did nothing. As for session labels (#1464), an untouched fallback is not written under the current language; an edited name is stored under it and the other languages are kept.
- fix(#1940): editing a VAT type keeps its names in the other languages. The Settings > VAT types edit dialog sent only `{ [locale]: name }` and `PUT /vat-types/{id}` stores `names` as sent, so every save deleted the other languages' names. It now sends the stored names with the current language merged in, as the category and treatment edits do; an untouched name shown through the es/en fallback is not written under the current language.
- feat(#1698): add `is_recurring` boolean on catalog items (migration `cat_0006` on the `catalog` branch, clinic-owned even on system items, exposed on `/odontogram-treatments` and `CatalogItemModal`) ("Allows instalments"): only these items accept a number of instalments in a treatment plan, prefilled to 12.
- fix: the catalog item modal labels its odontogram display types from `odontogram.treatments.types`; it read `odontogram.treatments.<type>`, which does not exist, so every option showed the raw key (filling, pulpitis, periapical_medium…).

- fix(#1527): `PUT /vat-types/{id}` follows the DELETE rule. Deactivating the default VAT type, unsetting it without another taking over, or making an inactive type the default is a 400; before, the type stayed `is_default: true, is_active: false`, `get_default_vat_type` found no default and new treatments were saved without VAT. The edit dialog locks the default type's Active and Default switches and turns a type active when it is made the default.
- fix(#1530): opening a treatment in the modal keeps its stored "Requires surfaces" and clinical category. A `watch` on the odontogram type re-derived both whenever an opening loaded the stored mapping, so saving untouched sent changed values: editing a system veneer or reconstruction (seeded with a surface type but `requires_surfaces: false`) was refused with 403 on the locked field, and clinic items lost a hand-set switch or category. Only a type the user picks in the select re-derives them now, and on system items the locked switch is left alone.
- fix(#1505): switching a per-surface treatment to another pricing strategy clears its `surface_prices`. The modal sends `surface_prices: null` but `update_item` skipped every `None` outside `_CLEARABLE_ITEM_FIELDS`, so the tiers stayed and the odontogram treatment bar kept the "Price by surface" marker and range. `surface_prices` is now clearable; an omitted key still leaves it untouched. `GET /odontogram-treatments` returns `surface_prices` only for `per_surface` items, which also covers rows switched before the fix.
- fix(#1463): choosing "No odontogram mapping" when editing a treatment removes its mapping. The modal left the key out of the PUT and `update_item` read a missing key and `null` alike as "unchanged", so the mapping stayed. The modal now sends `odontogram_mapping: null` and `update_item` deletes the row for an explicit `null`; an omitted key still leaves it untouched, and system items keep their seeded mapping.
- fix(#1464): the treatment modal sends each loaded session's stored `labels` back with the edited current-language name merged in. It sent only `{ [locale]: label }`, and the PUT replaces the whole template, so any edit (a price change too) deleted the session names in every other language. An untouched name shown through the es/en fallback is not written under the current language; a new session gets the current language only.
- fix(#1371): `GET /catalog/items` serves up to the 500 rows per page its `page_size` parameter allows. The service clamped to 100 while the response still said 500, so Settings > Catalog and the Sistema TS settings showed only the first 100 treatments of a larger catalog (the default one has 129). The limit is one constant, `MAX_ITEMS_PAGE_SIZE`, shared by the router and the service.
- fix(#1374): the treatment list search and `/items/search` match the values of `names` (any language), not the JSONB object cast to text, so "es", "en" or "fr" no longer match every item through the locale keys.
- fix(#1245): the treatment catalog list and search: a typed `%` or `_` now matches literally, as in payments (#1033). `%` used to list every row, and `ana_lopez` also matched `ana.lopez`.
- fix(#1233): the treatment create/edit modal repopulates its form on every opening, so "New treatment" no longer comes back prefilled with the item just created and a cancelled edit no longer reappears when the same row is edited again.
- fix(#1240): saving a per-surface item answered 500 (`TypeError: Object of type Decimal is not JSON serializable`). `surface_prices` tier prices are now dumped as strings for the JSONB column, the seeder's format, and a negative tier price is a 422 like `default_price`. Tier keys must be exactly "1".."5" and prices fit NUMERIC(10,2) (422 otherwise): a key such as "02" made pricing raise `KeyError`.

- fix(#1178): item price, cost and session price inputs show the clinic currency symbol and the sessions sum uses the clinic currency instead of a literal €.

- fix(#1028): `CatalogItemBrief` (search, popular) carries `vat_type_id`.

- fix(#861): an item's `vat_type_id` and a category's `parent_id` must be the clinic's. An unknown id was a 500. Another clinic's VAT type was stored, and budget lines made from the item snapshotted its rate. A category could be its own parent or descendant. Now each case is a 400, the same as the existing `category_id` check.

- fix: `POST /catalog/seed` answered 500 (`MultipleResultsFound`) when the clinic had its own VAT type at one of the preset's rates, such as a second 0% type next to the seeded exempt one. `_ensure_vat_types` now reuses the system row first, then the active one, the same tolerance #736 gave the treatment lookup.

- fix(#740): a treatment's price, cost or duration could not be removed.
  - Clearing the input and saving answered 422: a cleared input sends `""`,
    and Nuxt UI's `UInput` keeps `""` even for `type="number"`.
  - An explicit `null` returned 200 but changed nothing, because
    `update_item` skipped every `None`.
  - Now `""` reads as `None` on those three fields (create and update),
    and `update_item` stores an explicit `None` for them
    (`_CLEARABLE_ITEM_FIELDS`). Any other omitted or `None` field is still
    left untouched.
- fix(#736): a deleted treatment frees its internal code. `uq_catalog_item_clinic_code` is now a partial unique index over live rows (`cat_0005`); creating or renaming an item to a deleted item's code used to pass the duplicate check and 500 on the constraint.
- fix(#730): the Settings → Catalog pager never changed page. It used the Nuxt UI v3 `UPagination` binding (`:model-value` / `@update:model-value`, `:page-count`); v4 emits only `update:page` and pages by `items-per-page` (default 10). Items after the first 20 were only reachable through search.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix(#701): `Category{Create,Update}.icon` is capped at the column
  length (`VARCHAR(50)`) instead of 500-ing on the INSERT.

- feat(i18n): Hindi (`hi`) locale: Hindi names for the default VAT types and the seeded catalog (categories, treatments, sessions).
- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- feat(i18n): Telugu (`te`) names for the seeded catalog (categories, treatments, sessions) and the default VAT types.
- fix(#326): the catalog onboarding rule carries `permission: 'catalog.read'` (module-activation-aware gating).

- refactor(#126): agent-tool name resolution delegates to the shared `app.core.i18n_names.catalog_name` helper; all-empty name dicts now resolve to `None` instead of an empty string.

- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).


- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- fix(#101): a failed catalog load shows an error banner with Retry instead of the 'no items' empty state (which even offered the seed CTA on a mere fetch failure).

- fix(#127): every icon-only button in the module's frontend has an i18n-sourced `aria-label` (screen readers announced them as just "button").

- feat(#204): `VatType.legal_note` (`cat_0004`) — statutory clause invoices print when a line uses the VAT type. The "es" preset seeds the art. 20.Uno.5º LIVA exemption text on the exempt type (migration backfills existing ES clinics); the generic preset stays clean. Exposed on the VAT type schemas; editable on system types alongside `is_default` (#237 precedent).

- fix(#237): `PUT /catalog/items/{id}` no longer rejects every edit on
  system items. Price, cost, VAT, names, duration, sessions and `is_active`
  are editable; only structural fields (`SYSTEM_ITEM_LOCKED_FIELDS`) return
  403 when changed. Modal: `is_active` switch enabled, tooltip on the
  *System* badge, 403 toast shows the server detail.
- fix: the treatment modal sent `odontogram_mapping.visualization_rules`
  as the legacy string list, so saving any mapped treatment (create or
  edit) failed with 422. It now sends only type + clinical category; the
  layered rules stay server-owned.
- fix: `GET /catalog/odontogram-treatments` also returns **unmapped
  global-scope items** (`global_mouth`/`global_arch`) with
  `odontogram_treatment_type`/`clinical_category` as `null` — hygiene and
  diagnostic treatments (limpieza, primera visita, radiografía…) were
  invisible to the TreatmentBar because none of them carries a
  `TreatmentOdontogramMapping`. Unmapped tooth/multi_tooth items stay
  excluded; `/by-category` skips the null category (contract unchanged).
  `OdontogramTreatmentResponse` mapping fields are now nullable/defaulted.

- fix(#184): type-check clean — VAT-type toasts use semantic colours; `useCatalog` passes typed payloads to `useApi` without `Record` casts; `CatalogItemModal` builds a typed payload (create narrows the required fields instead of casting), option lists are typed to the form's unions, `UTextarea :rows` is a number; VAT badge colours are `UiColor`.
- feat(onboarding): the `catalog-empty` getting-started step resolves inline — `CatalogSeedQuickModal` calls `POST /catalog/seed` from the dashboard card, or hands off to `/settings/catalog`.

- feat: `POST /catalog/seed` (`catalog.admin`) loads the stock VAT types, categories and treatments for the clinic — idempotent repair path for installs created before `clinic.created` seeding existed (≤ v2.2.2) or where that seed failed silently. Surfaced as "Load default catalog" in the empty state of `/settings/catalog`.
- feat: category management UI (`CatalogCategoriesModal`) — create, rename, reorder, deactivate/reactivate from `/settings/catalog`. The category CRUD endpoints and composable existed with no consumer; the treatment modal requires a category, so a clinic with none could not create treatments.
- fix: `PUT /catalog/categories/{id}` now finds inactive categories, so a soft-deleted category can be reactivated (`is_active: true`); previously 404.
- fix: `seed_catalog` summary reports `vat_types` *created* (was the preset size), consistent with `categories`/`items`.
- refactor: `seed_clinic_defaults(db, clinic_id)` derives `vat_preset`/`with_prices` from the clinic row; `on_clinic_created` and the seed endpoint share it.
- docs(#183): `on_clinic_created` documented as own-session — `clinic.created` is published after setup commits, and seeding must not stretch the signup transaction.
- feat(onboarding): getting-started rule `catalog-empty` (frontend plugin) — flags a clinic with no catalog items on the dashboard card.

- feat(onboarding): subscribe to `clinic.created` — seed VAT types by country preset (`VAT_PRESETS`: `es` | `generic`), categories and the default catalog for every new clinic; `seed_catalog(..., vat_preset, with_prices)` (non-EUR → prices 0).

- i18n: add `ta` fallback to the agent-tool catalog name resolver so
  Tamil-localized treatment names resolve.

- fix(i18n): the REST-AMAL seed item had its Tamil name under a stray
  `"name"` key instead of `"ta"` (#165 follow-up).

- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- fix(ui): surface the API error instead of a generic toast in the VAT-type composable (load, create, update, delete).
  `catch {}` discarded the server's message, so any failure read as
  "Error" with no way to tell what went wrong. Now via
  `errorMessage()` / `errorDetail()`.

- i18n: add `pt` fallback to the agent-tool catalog name resolver so
  Portuguese-localized treatment names resolve.

- fix(frontend): error toasts in `useCatalog` now show the exact API
  error `detail` (string or 422 validation list) instead of always
  falling back to the generic "Error al crear/actualizar/eliminar"
  message. Generic text remains the fallback for network errors.

- i18n: correct French dental terminology in seed data (Contention,
  Bracket, Scellement de sillons, Fluoration, Diagnostic, ...).

- i18n: add French names/descriptions to seed data (categories,
  treatment items, session labels, VAT type names).

- feat(tools): expose `list_catalog_items` + `get_catalog_item` READ
  agent tools (wrap `CatalogService`) so the copilot can read the
  treatment catalog — name, code, category, price, duration, scope.

- feat(seed): cover advanced surgical, periodontal and orthodontic
  techniques that any modern Spanish clinic offers and the Gesdén
  importer was previously dumping into ``Importado de Gesdén``. New
  catalog items: ``SURG-PRP`` (Plasma rico en plaquetas / PRGF),
  ``SURG-PERIIMP`` (tratamiento de periimplantitis), ``SURG-BONE-VERT``
  + ``SURG-BONE-HORIZ`` (aumento óseo vertical y horizontal),
  ``SURG-SINUS-CLOSED`` (elevación de seno cerrada / atraumática),
  ``PERIO-GINGIV`` (gingivectomía), ``PERIO-SURG-RESECT`` +
  ``PERIO-SURG-REGEN`` (cirugía periodontal resectiva y regenerativa),
  ``ORTO-TAD`` (microtornillo / anclaje esquelético temporal),
  ``ENDO-APICOFORM`` (apicoformación), ``PED-SPACE-COMPOUND``
  (mantenedor de espacio compuesto). Renames ``PED-FILL-TEMP`` from
  "Obturación en pieza temporal" to "Obturación en dentición
  temporal" — the standard Spanish wording, disambiguates from
  ``REST-TEMP`` (temporary filling material on any tooth).
- feat(seed): broaden coverage for Gesdén imports — add 36 treatments
  across diagnóstico (urgencia, segunda opinión, telerradiografía),
  preventivo (tartrectomía con curetaje, profilaxis infantil),
  restauradora (reconstrucción amplia, recementado de corona, corona
  sobre endodonciado, pilares de cicatrización/definitivo, reparación
  de obturación), endodoncia (apertura cameral urgente, recambio
  medicación, endo en temporal), periodoncia (curetaje por sextante,
  estudio periodontal, férula post-RAR), cirugía (injerto conectivo,
  alargamiento coronario, exéresis de quiste, exodoncia de incluido,
  regularización ósea), ortodoncia (cementado / descementado de
  bracket, separadores, expansor palatino), estética (reconstrucción
  estética, eliminación de pigmentación), prótesis (provisional
  removible, ajuste oclusal), odontopediatría (extracción / obturación
  en temporal, pulpectomía). Lifts the seed from 82 to 118 items so
  the migration_import fuzzy matcher finds a real destination instead
  of dumping treatments in ``Importado de Gesdén``.
- feat(seed): add catalog items for implant-supported crowns —
  ``REST-CROWN-IMPL-MC`` (metal-ceramic), ``REST-CROWN-IMPL-ZIR``
  (zirconia) and ``REST-CROWN-IMPL-PROV`` (provisional). They map to
  the new odontogram clinical types ``crown_on_implant`` and
  ``provisional_crown_on_implant``.
- feat(sessions): new ``CatalogItemSession`` entity defines named,
  priced steps for treatments billed in stages (e.g. crown: "Toma de
  medidas" 200€ + "Colocación" 600€). Sum of session prices must
  equal the item ``default_price`` (422 on mismatch). Updates replace
  the template atomically. Migration ``cat_0003`` adds the table.
  Frontend admin ``CatalogItemModal`` gets a "Sesiones" section with
  editor + sum-validation chip.
- perf(list): ``CatalogService.list_items`` now counts directly via
  ``COUNT(TreatmentCatalogItem.id)`` instead of materialising the
  joined data query as a subquery.
- fix(isolation): drop the cross-module imports of
  ``billing.InvoiceItem`` and ``budget.BudgetItem`` from
  ``CatalogService.get_popular_items``. Catalog is foundational
  (``manifest.depends = []``) — importing consumer-module models
  inverted the DAG and blocked uninstall of billing / budget. The
  usage ranking now reads the sibling tables through a single raw
  ``UNION ALL`` SQL fragment and falls back to the most recent
  active items when a clinic has no budgets / invoices yet.
- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).

## 0.1.0 — initial

- Treatment catalog with categories.
- VAT types with versioning.
- Pricing rules in `pricing.py`.
- Idempotent seed in `seed.py`.
