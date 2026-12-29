---
module: treatment_consumables
screen: index
route: /treatment-consumables
related_endpoints:
  - GET /api/v1/treatment_consumables
  - POST /api/v1/treatment_consumables
  - PATCH /api/v1/treatment_consumables/{id}
  - DELETE /api/v1/treatment_consumables/{id}
  - GET /api/v1/treatment_consumables/link-options
related_permissions:
  - treatment_consumables.read
  - treatment_consumables.write
related_paths:
  - backend/app/modules/treatment_consumables/frontend/pages/treatment-consumables/index.vue
last_verified_commit: 5103972f
---

# Treatment consumables

Maps each catalog treatment to the inventory items it uses, and how
many of them (e.g. root canal → 2 anesthetic vials). When a linked catalog treatment is marked performed, the linked quantities may be deducted from stock automatically. Deleting that treatment, or setting it back to planned, puts back exactly what was deducted; performing it again deducts again. Link notes are informational; they do not set conditions for deduction.

## What you can do

- **Link a consumable**: each side has its own search box — find a
  treatment, find an inventory item, set the quantity and an optional
  note ("per session", "only if surgery"), confirm. Both sides are
  validated against your clinic; linking the same pair twice is
  rejected with a message.
- **Edit** the quantity and the note of any existing link.
- **Unlink** with confirmation.
- The history table shows every link with resolved names from both
  modules, the quantity with the item's own unit, and the note.
  Newest first, paginated.
- An item deactivated in inventory keeps its links and shows an
  **Inactive** badge. Performing the treatment does not deduct it;
  reactivate the item to deduct it again, or unlink it.

## Who can use it

Admins manage links; dentists have read access. Requires the
`inventory` module to be installed.
