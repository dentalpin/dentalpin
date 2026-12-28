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

> _Esqueleto generado automáticamente — reemplazar con documentación real cuando se toque este módulo._

_Pantalla `/settings/vat-types` del módulo `catalog`._

## Permisos

- `catalog.read`
- `catalog.write`
- `catalog.admin`

## Para qué sirve

Muestra los tipos de IVA de la clínica y permite a un administrador crearlos, editarlos y desactivarlos.

- **Tipo de IVA predeterminado:** los tratamientos nuevos lo usan cuando no se elige otro. Siempre permanece activo: en la ventana de edición sus interruptores Activo y Predeterminado están bloqueados. Para cambiarlo, abre otro tipo de IVA y activa *Establecer como predeterminado*; el anterior deja de serlo.
- Activar *Establecer como predeterminado* en un tipo inactivo también lo activa.
- **Nombre:** el nombre se guarda en el idioma en que está la interfaz. Los nombres ya escritos en otros idiomas se conservan; para nombrar un tipo de IVA en otro idioma, cambia el idioma de la interfaz y edítalo.
