# Treatment consumables module

Junction linking catalog treatments to the inventory items they
consume, with quantity per link (root canal → 2 anesthetic vials).
Also hosts the auto-deduction handler for the inventory core upgrade
(#226) via subscription inversion — see Events below.
`depends: ["catalog", "inventory"]`; writes only to its own table
(stock changes go through `InventoryService`, never direct writes).

## Public API

Routes mounted at `/api/v1/treatment_consumables/`.

- `GET    /treatment_consumables`              — list links (resolved names), filterable by treatment/item, paginated; `treatment_consumables.read`
- `GET    /treatment_consumables/link-options` — search-based picker data from both modules; `treatment_consumables.read`
- `POST   /treatment_consumables`              — create link (validates both endpoints in-clinic; 409 on duplicate pair, raised from the unique constraint so concurrent creates never surface a 500); `.write`
- `PATCH  /treatment_consumables/{id}`         — update quantity and/or note (omit `note` to keep it, `""` to clear it); `.write`
- `DELETE /treatment_consumables/{id}`         — unlink; `.write`

## Dependencies

`depends: ["catalog", "inventory"]` — real DB-level FKs into both;
CI-enforced against the manifest. Reads them (ADR 0002), never writes.
The migration mirrors this: `tc_0001` declares
`depends_on = ("cat_0004", "inv_0001")` so a fresh `upgrade heads`
creates the referenced tables first, and Alembic tears the branch down
together with `inventory` when its dependency is downgraded
(migration-graph ordering is separate from module install ordering).

## Events

Emits nothing. Consumes `odontogram.treatment.performed`
(`events.on_treatment_performed`, transactional per ADR 0019):
resolves this module's links for the performed catalog item and calls
`InventoryService.apply_consumption` with the `(item_id, quantity)`
pairs, skipping links to a deactivated inventory item (#1930; the
links stay, the list and the tool flag them with `item_is_active`).
For `pricing_strategy=per_tooth`, multiply each link quantity by the
length of `tooth_numbers` (#1363). Use one quantity when no teeth are
present, the strategy is missing, or any other strategy applies.
Subscription inversion (#226): this module already depends on
inventory, so subscribing here avoids a dependency cycle and raw
cross-module SQL. Payload keys read: `clinic_id`, `catalog_item_id`,
`treatment_id` (idempotency reference), `performed_by`/`changed_by`/
`user_id` (actor). Also consumes `odontogram.treatment.deleted` and
`odontogram.treatment.status_changed` (leaving `performed`): calls
`InventoryService.reverse_consumption`, which puts back exactly what the
treatment's performance deducted, read from inventory's ledger by
reference, never from the current links (#1359). Re-performing deducts
again. Details: docs/technical/treatment_consumables/events.md.

## Permissions

`treatment_consumables.read`, `.write`. Default grants: admin full,
dentist read-only.

## Tools exposed

| Tool | Category | Wraps | Permission |
|---|---|---|---|
| `get_treatment_consumables` | READ | `TreatmentConsumablesService.list_links` | `treatment_consumables.read` |

Structured mapping data only — no free prose — stays cloud-eligible.
