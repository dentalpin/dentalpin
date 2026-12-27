---
module: catalog
screen: vat-types
route: /settings/vat-types
related_endpoints:
  - DELETE /api/v1/catalog/categories/{category_id}
  - DELETE /api/v1/catalog/items/{item_id}
  - DELETE /api/v1/catalog/vat-types/{vat_type_id}
  - GET /api/v1/catalog/categories
  - GET /api/v1/catalog/categories/{category_id}
  - GET /api/v1/catalog/items
  - GET /api/v1/catalog/items/popular
  - GET /api/v1/catalog/items/search
  - GET /api/v1/catalog/items/{item_id}
  - GET /api/v1/catalog/odontogram-treatments
  - GET /api/v1/catalog/odontogram-treatments/by-category
  - GET /api/v1/catalog/vat-types
  - GET /api/v1/catalog/vat-types/default
  - GET /api/v1/catalog/vat-types/{vat_type_id}
  - POST /api/v1/catalog/categories
  - POST /api/v1/catalog/items
  - POST /api/v1/catalog/vat-types
  - PUT /api/v1/catalog/categories/{category_id}
  - PUT /api/v1/catalog/items/{item_id}
  - PUT /api/v1/catalog/vat-types/{vat_type_id}
related_permissions:
  - catalog.read
  - catalog.write
  - catalog.admin
related_paths:
  - backend/app/modules/catalog/frontend/pages/settings/vat-types/index.vue
last_verified_commit: 5103972f
---

# /settings/vat-types

> _Scaffolded stub — replace with proper documentation when this module is next touched._

_Screen `/settings/vat-types` of the `catalog` module._

## Permissions

- `catalog.read`
- `catalog.write`
- `catalog.admin`

## What this screen does

Lists the clinic's VAT types and lets an administrator create, edit and deactivate them.

- **Default VAT type:** new treatments take this type when none is chosen. It always stays active: its Active and Default switches are locked in the edit window. To change it, open another VAT type and turn on *Set as default*; the old one stops being the default.
- Turning on *Set as default* for an inactive type also turns it active.
- **Name:** the name is saved in the language the interface is in. Names already entered in other languages are kept; to name a VAT type in another language, switch the interface language and edit it.
