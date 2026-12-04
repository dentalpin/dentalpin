---
module: treatment_consumables
last_verified_commit: 6db5f3eb
---

# Consumibles por tratamiento

Vincula cada tratamiento del catálogo con los artículos de inventario
que consume, y en qué cantidad (p. ej. endodoncia → 2 viales de
anestésico). Al registrar la realización de un tratamiento vinculado, las cantidades asociadas pueden descontarse automáticamente del stock. Si se elimina ese tratamiento o se vuelve a marcar como planificado, se devuelve al stock exactamente lo descontado; si se vuelve a realizar, se descuenta de nuevo. Las notas del vínculo son informativas y no establecen condiciones para el descuento.

Requiere tener instalado el módulo `inventory`.

## Pantallas

- [Consumibles por tratamiento](./screens/index.md): histórico de
  vínculos con buscadores hacia ambos módulos, edición de cantidad y
  desvinculación con confirmación.
