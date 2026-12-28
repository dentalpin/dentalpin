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

# Consumibles por tratamiento

Asocia cada tratamiento del catálogo con los artículos de inventario
que utiliza, y cuántos (p. ej. endodoncia → 2 viales de anestésico).
Al registrar la realización de un tratamiento vinculado, las cantidades asociadas pueden descontarse automáticamente del stock. Si se elimina ese tratamiento o se vuelve a marcar como planificado, se devuelve al stock exactamente lo descontado; si se vuelve a realizar, se descuenta de nuevo. Las notas del vínculo son informativas y no establecen condiciones para el descuento.

## Qué puedes hacer

- **Vincular un consumible**: cada lado tiene su propio buscador —
  busca un tratamiento, busca un artículo de inventario, indica la
  cantidad y una nota opcional («por sesión», «solo si hay cirugía») y
  confirma. Ambos lados se validan contra tu clínica; vincular dos
  veces el mismo par se rechaza con un aviso.
- **Editar** la cantidad y la nota de cualquier vínculo existente.
- **Desvincular** con confirmación.
- La tabla histórica muestra todos los vínculos con los nombres
  resueltos de ambos módulos, la cantidad con la unidad del artículo y
  la nota. Del más reciente al más antiguo, paginados.
- Un artículo desactivado en el inventario conserva sus vínculos y
  muestra la etiqueta **Inactivo**. Al realizar el tratamiento no se
  descuenta; reactiva el artículo para que vuelva a descontarse, o
  desvincúlalo.

## Quién puede usarlo

Los administradores gestionan los vínculos; los dentistas tienen
acceso de lectura. Requiere el módulo `inventory` instalado.
