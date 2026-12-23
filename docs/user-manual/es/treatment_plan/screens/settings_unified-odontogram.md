---
module: treatment_plan
screen: settings-unified-odontogram
route: /settings/clinical/unified-odontogram
related_endpoints:
  - GET /api/v1/treatment_plan/settings
  - PUT /api/v1/treatment_plan/settings
related_permissions:
  - treatment_plan.plans.read
  - admin.clinic.write
related_paths:
  - backend/app/modules/treatment_plan/frontend/components/settings/UnifiedOdontogramSettingsPage.vue
  - backend/app/modules/treatment_plan/frontend/plugins/settings.client.ts
  - backend/app/modules/treatment_plan/router.py
last_verified_commit: 9d65f70c
---

# Odontograma único (ajustes)

Opción por clínica para activar el odontograma único en la ficha clínica del
paciente. Está desactivada por defecto.

## Qué cambia

- **Paciente › Clínico › Diagnóstico** muestra el odontograma único en lugar de
  la vista clásica de Diagnóstico para todos los usuarios con permiso
  `treatment_plan.plans.read`.
- Los tratamientos anotados como necesarios entran directamente en el plan en
  borrador del paciente y se confirman para generar el presupuesto.
- Los trabajos previos y los hallazgos diagnósticos se mantienen separados del
  plan y del presupuesto.
- Desactivar el ajuste devuelve de inmediato la vista clásica de Diagnóstico
  sin perder ningún dato.
- Los puentes y las férulas todavía no están disponibles en esta vista.

## Activar o desactivar

> Requiere `admin.clinic.write`.

1. Abre **Ajustes › Clínica › Odontograma único**.
2. Revisa el resumen de cambios.
3. Activa o desactiva **Activar el odontograma único en esta clínica**. El
   cambio se guarda al instante para la clínica actual.

## Pantallas relacionadas

- [Manual de odontograma](../../odontogram/index.md) — flujo clínico del
  odontograma clásico y del odontograma único.
- [Bandeja de planes](./treatment-plans.md) — gestión y seguimiento de planes
  de tratamiento.
