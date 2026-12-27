# Changelog — inventory module

## Unreleased

- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#1808): the stock page's quick +/- buttons send no note; they reused the adjust popover's note, which Apply did not clear, so a note typed for one item was saved on every later +/- click of any item. Apply now resets the popover form.
- fix(#1745): `create_inventory_item` and `adjust_inventory_stock` pass `ctx.supervisor_id`, so the item's `created_by` and the stock movement's author name the user who confirmed the copilot action (both were empty).
- fix(#1768): the `list_inventory_items` copilot tool takes `search` (as `GET /`) and `page`, and answers `page` and `has_more`; it only ever read the first `limit` (max 100) items, so an item past them had no id for `adjust_inventory_stock` / `get_stock_movements`.
- fix(#1359): `reverse_consumption` books a `correction` movement for exactly what a treatment's auto-deduction applied (read from its ledger rows by reference). A consumption is now skipped only while the same reference's deduction is outstanding, so a reverted treatment deducts again when performed again; `inv_0003` replaces the partial unique index `uq_stock_movements_consumption_ref` with the plain `ix_stock_movements_reference`.
- fix(#1375): `GET /` takes `search` (name substring, case-insensitive) so the procurement pickers can reach every item instead of the first 100.

- fix(#1151): `PATCH /{id}` with `name`, `category`, `unit`, `min_quantity` or `is_active` set to `null` is a 422 instead of a 500.

- fix(#1050): the edit form sends `stock_quantity` only when it was changed; resending the loaded value undid receipts and adjustments made meanwhile.

- fix(#768): the row locks in `apply_movement` / `update_item` now re-read the locked row (`populate_existing`). A `SELECT … FOR UPDATE` on a row already in the session returned the cached instance with its pre-lock values: `adjust_stock` loads the item first, so a concurrent adjustment was lost (+5 and +5 on 10 ended at 15). This undid the #153 fix.

- fix(#750): deleting an item without stock history that is linked to a supplier, a treatment (consumables) or a purchase-order line answered 500. Those links live in modules that depend on inventory, and their FKs have no ondelete. The DELETE now runs in a savepoint and answers 409 `item_in_use`; the page shows a localised "deactivate it instead" toast (`inventory.cannotDeleteInUse`, all 12 locales).

- fix(#740): clearing an item's unit cost saves it as empty. The cleared input sent `""`, which the `Decimal` field answered with 422.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix(#677): the `adjust_inventory_stock` / `get_stock_movements` tool
  parameter `item_id` is typed `UUID` instead of `str = Field(min_length=1)`,
  a constraint that admitted any non-empty string.
  The tool schema now advertises `format: uuid`, and a malformed id is
  rejected by `tool_registry.call`'s validation step naming the parameter,
  rather than reaching the handler and raising `badly formed hexadecimal
  UUID string`, which named nothing.

- feat(i18n): Hindi (`hi`) locale for the module's frontend layer.

- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- feat(#232): sidebar entry grouped under the Inventory header (`nav.section` "inventory").
- `InventoryService._apply_movement` renamed to `apply_movement`: it is the
  non-committing, row-locked entry point dependents use to move stock inside
  their own transaction (first consumer: `purchase_orders` receiving).
- feat(i18n): Arabic (ar) locale for the module's frontend layer.

- fix(#226): auto-deduction idempotency — a duplicate delivery of the
  same treatment (same `reference_type`/`reference_id`/item) now bails
  in `InventoryService.apply_movement` **before** touching stock, so
  re-publishes are a true no-op (the partial unique index remains the
  concurrency backstop instead of the only guard). Previously the second
  delivery suppressed the movement row but still decremented the stock.

- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- feat(#131): German (de) locale for the module's frontend layer.
- feat(#144, #132): Polish (pl) and Italian (it) locales for the module's frontend layer.

## 0.2.0 — core upgrade (#226)

- **Stock movement ledger** (`stock_movements`, migration inv_0002 on
  the inventory branch): every quantity change — opening stock, manual
  adjustments, absolute-set corrections, auto-deductions — is recorded
  append-only with reason, note, business reference and actor. The
  ledger sums exactly to on-hand stock.
- **Audit trail semantics**: items with ledger history can no longer be
  hard-deleted (409); they are deactivated instead (`is_active`), and
  the list hides inactive rows by default.
- **Cost tracking**: `unit_cost` per item (create/edit/response) plus a
  `GET /inventory/valuation` endpoint totalling on-hand value over items
  with a known cost.
- **Auto-deduction** of linked consumables via subscription inversion
  (#226): `treatment_consumables` handles `odontogram.treatment.performed`,
  reads its own links table with its own ORM model, and calls
  `InventoryService.apply_consumption` as a clean public primitive.
  Duplicate deductions for the same treatment are silently ignored via
  a partial unique index (idempotent, at-least-once bus contract per
  ADR 0019). Underflow clamps at zero with the applied delta recorded.
- Adjustments now carry a reason (restock/consumption/adjustment/
  correction) and optional note; the actor is attributed from the
  request context. Agent tools gain reason/note and a new
  `get_stock_movements` READ tool.
- Frontend: valuation badge, unit-cost column + edit field, per-item
  movements modal, reason/note in the adjust popover; layer upgraded to
  seven locales (de/hu added).
- Migration inv_0002 (same branch); uninstall round-trip updated for
  both tables.

## 0.1.0 — initial release

- Standalone stock list: clinic-scoped item CRUD with categories
  (consumables / equipment / office / other), units, per-item minimum
  quantities and notes.
- Atomic stock adjustments (`POST /{id}/adjust`) guarded at the DB
  level — CHECK constraint plus a single-UPDATE floor guard — so
  concurrent changes can never drive stock negative (PR #153 race
  post-mortem, roadmap #220).
- Low-stock awareness: `is_low_stock` per item (`stock <= min`),
  SQL-level `?low_stock=true` filter, and an
  `inventory.low_stock` event fired transactionally (ADR 0019) on each
  not-low → low crossing.
- Server-side pagination; whole-team read+write by default.
- `auto_install=False`, `removable=True`; own Alembic branch with
  uninstall round-trip and tenant-isolation tests.
- Agent tools: `list_inventory_items`, `create_inventory_item`,
  `adjust_inventory_stock` (free-prose marked).
- Review follow-ups (PR #277): fixed sidebar icon (`i-lucide-package`),
  `nav.inventory` in de/hu host locales, low-stock-event crossing test,
  error/success toasts, labelled form fields, clearable category filter,
  translated category cells, trimmed quantity decimals, arbitrary-delta
  adjust popover, responsive column hiding on narrow screens; dropped
  the unused `reason` field from the adjust payload (no movements table
  until #226).
