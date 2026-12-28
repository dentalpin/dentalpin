---
module: purchase_orders
screen: suppliers
route: /procurement/suppliers
last_verified_commit: c84c3c08
related_endpoints:
  - GET /api/v1/suppliers
  - POST /api/v1/suppliers
  - PATCH /api/v1/suppliers/{id}
  - DELETE /api/v1/suppliers/{id}
related_permissions:
  - suppliers.read
  - suppliers.write
related_paths:
  - backend/app/modules/purchase_orders/frontend/pages/procurement/suppliers/index.vue
---

# Proveedores

En la entrada **Proveedores**. La lista muestra los proveedores de la
clínica por nombre, con búsqueda y filtros de preferidos e inactivos.

## Qué puedes hacer

- **Crear** un proveedor con datos de contacto, web, condiciones de
  pago, plazo en días y marca de preferido.
- **Editar** el nombre, las condiciones y el contacto.
- **Eliminar** un proveedor. Sus pedidos anteriores lo siguen mostrando;
  sus precios de artículos salen de la lista de Artículos y ya no se puede
  elegir para un pedido o precio nuevo.
