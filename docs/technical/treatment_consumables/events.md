# treatment_consumables — events

## Emitted

None — link lifecycle needs no asynchronous reactions.

## Consumed

### `odontogram.treatment.performed`

Constant: `EventType.ODONTOGRAM_TREATMENT_PERFORMED`. Handler:
`events.on_treatment_performed` (#226).

Payload keys read: `clinic_id`, `catalog_item_id` (both required —
missing/malformed means no-op), `treatment_id` (idempotency reference;
malformed degrades to an unreferenced deduction), and
`performed_by`/`changed_by`/`user_id` (actor attribution, first match).

For `pricing_strategy=per_tooth`, the handler multiplies the linked
quantity by the number of entries in `tooth_numbers` before applying the
stock limit. Three crowns thus use three blanks at one blank per tooth.
An empty or missing tooth list, a missing strategy or any other pricing
strategy keeps the original quantity. A bridge priced per role still
consumes one linked quantity (#1363).

The handler resolves this module's own links for the performed catalog
item and calls `InventoryService.apply_consumption` with the resolved
`(inventory_item_id, quantity)` pairs — **subscription inversion**:
this module already depends on `inventory`, so subscribing here (rather
than inventory reading this module's table) avoids both a dependency
cycle and raw cross-module SQL that CI cannot see. Inventory has no
knowledge of treatment_consumables; it just applies pre-resolved
deductions, clamped at zero, idempotent per treatment (see
`docs/technical/inventory/events.md` and `overview.md`). Links to a
deactivated inventory item (`InventoryItem.is_active = false`) are
skipped and logged, not deducted; the links themselves are kept (#1930).

### `odontogram.treatment.deleted` / `odontogram.treatment.status_changed`

Constants: `EventType.ODONTOGRAM_TREATMENT_DELETED`,
`EventType.ODONTOGRAM_TREATMENT_STATUS_CHANGED`. Handlers:
`events.on_treatment_deleted`, `events.on_treatment_status_changed`
(the latter only when `old_status == "performed"` and `new_status` is
not, #1359).

Payload keys read: `clinic_id`, `treatment_id` (both required —
malformed means no-op), `changed_by`/`deleted_by` (actor attribution).

Both call `InventoryService.reverse_consumption`, which reads the
treatment's own `consumption` ledger rows by reference — not this
module's current links, which may have changed since — and books one
`correction` movement per item for exactly what was applied (a
deduction clamped at zero reverses zero). A treatment that deducted
nothing, or was already reversed, is a no-op. Performing it again
afterwards deducts again. Mirrors payments un-booking the revenue
(#896).

## Transaction model

Transactional handler (ADR 0019): runs on the publisher's session, so a
rolled-back treatment performance rolls its deductions back with it, and
a rolled-back delete or status change rolls back its reversal.
