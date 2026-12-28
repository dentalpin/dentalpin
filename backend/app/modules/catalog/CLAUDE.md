# Catalog module

Treatment catalog, categories, VAT types. Foundational pricing source
of truth for budgets and billing.

## Public API

Routes mounted at `/api/v1/catalog/`.

## Dependencies

`manifest.depends = []`. Foundational.

## Permissions

`catalog.read`, `catalog.write`, `catalog.admin`.

## Tools exposed

Agent tools in `tools.py` (wrap `CatalogService`, no logic duplicated).

| Tool | Category | Wraps | Permission |
|---|---|---|---|
| `list_catalog_items` | READ | `CatalogService.list_items` | `catalog.read` |
| `get_catalog_item` | READ | `CatalogService.get_item` | `catalog.read` |

Both filter by `ctx.clinic_id`. `names`/`descriptions` are localized
JSONB; the tools collapse to `es` → `en` → first value for the agent.

## Events emitted

None.

## Events consumed

- `clinic.created` → `events.on_clinic_created` (own-session) seeds VAT
  types / categories / treatments via `seed.seed_clinic_defaults`. Failures
  are logged, not raised; the `catalog-empty` getting-started rule surfaces
  an empty catalog and `POST /catalog/seed` repairs it (same function).

## Lifecycle

- `removable=False`. Budget, billing, odontogram, treatment_plan all
  depend on this.

## Gotchas

- **Session template** (``CatalogItemSession``) is optional per item;
  when present, the sum of ``default_price`` across sessions must
  equal the item's ``default_price`` (tolerance ±0.01). PUT
  ``/items/{id}`` with ``sessions`` (list, even empty) replaces the
  template atomically via ORM ``item.sessions.clear()`` + re-append;
  omitting the key preserves the existing template. Because the
  replace is whole, a client must send each session's full ``labels``
  map back (``CatalogItemModal`` merges the edited current-language
  name into it, #1464), or the other languages are lost. Consumers
  (treatment_plan) snapshot this template at plan-add time.
- **VAT types are versioned** — when changing a VAT rate, create a new
  version rather than mutating in place. Historical invoices must
  reproduce their original VAT.
- **The default VAT type stays active and default** — `get_default_vat_type`
  only returns an active default, so DELETE and PUT `/vat-types/{id}` both
  answer 400 when a change would deactivate the current default, unset it
  without another taking over, or make an inactive type the default
  (#1527). The default moves only by setting `is_default: true` on another
  active type. A row already left default+inactive can be repaired with
  `is_active: true` or `is_default: false`.
- **`PUT /vat-types/{id}` replaces `names`** — like categories and items,
  the service stores the dict as sent; the Settings > VAT types edit
  dialog merges the current-language name into the stored names (#1940).
- **`VatType.legal_note`** — statutory clause the invoice PDF prints
  when a line uses the type (e.g. the Spanish dental exemption,
  art. 20.Uno.5º LIVA — seeded by the `es` preset, backfilled by
  `cat_0004`). Clinic-owned even on system types (editable alongside
  `is_default`, #237 precedent). Billing reads it via
  `vat_legal_notes_for_invoice` (#204).
- **Name search matches values only** — `_names_contain` in `service.py`
  runs `EXISTS (… jsonb_each_text(names) … fold_contains)`. Never search
  `cast(names AS text)`: it also matches the locale keys, so "es" listed
  every item (#1374). Both search paths fold the code and localized names.
- **Deleting a category only deactivates it** — its treatments stay active and
  every picker (`/items`, `/items/search`, `/odontogram-treatments`) keeps
  offering them. Settings → Catalog lists them under a "Treatments in deleted
  categories" group so they stay editable (#1932).
- **Pricing rules live in `pricing.py`** — keep service code thin and
  delegate calculations there.
- **Seed data** is shipped via `seed.py` and idempotent — re-running it
  must not duplicate categories. `seed_clinic_defaults` is the single entry
  point (derives preset/prices from the clinic); `seed_catalog` is the
  low-level worker.
- **System items are partially locked** — `SYSTEM_ITEM_LOCKED_FIELDS` in
  `router.py` (code, category, pricing strategy, scope, diagnostic,
  surfaces) return 403 only when the value actually changes; price, cost,
  VAT, names, duration, sessions, `is_recurring` (#1698) and `is_active` are clinic-owned and
  editable. Rows are per-clinic and downstream consumers snapshot the
  price, so editing it never rewrites history (#237).
- **`update_item` treats `None` as "not sent"** except for the nullable
  `default_price`, `cost_price`, `default_duration_minutes` and
  `surface_prices` (`_CLEARABLE_ITEM_FIELDS`), where an explicit `null`
  (or a cleared input's `""`, read as `None` by the schema) clears the
  value (#740). The modal sends `surface_prices: null` when the strategy
  leaves per_surface (#1505); `pricing_config` is not clearable (the modal
  has no editor for it and always sends it back as loaded).
  `GET /odontogram-treatments` only returns `surface_prices` for
  `per_surface` items.
  `odontogram_mapping` is tri-state too: omitted = untouched, a dict =
  create/update, explicit `null` = delete the mapping row (the modal's
  "No odontogram mapping", #1463). System items keep their seeded mapping:
  the router drops the key before the service sees it.
- **`surface_prices` is plain JSONB** — tier prices are stored as
  strings (`{"1": "60.00", ...}`, the seeder's format); the `SurfacePrice`
  schema type dumps the request's Decimals that way, since `json.dumps`
  cannot encode a Decimal (#1240). `pricing.py` reads them with
  `Decimal(str(v))`, so numbers stay readable too. Keys must be
  exactly "1".."5" (`_check_surface_tiers`): pricing reads back
  `surface_prices[str(int(k))]`, so "02" would be a KeyError.
- **Categories are mandatory on items** (`category_id` NOT NULL). Anything
  that can leave a clinic with zero categories blocks treatment creation —
  keep the seed endpoint and the categories UI working.

## Related ADRs

- `docs/adr/0001-modular-plugin-architecture.md`

## CHANGELOG

See `./CHANGELOG.md`.
