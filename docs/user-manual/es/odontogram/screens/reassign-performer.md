---
module: odontogram
screen: reassign-performer
route: /odontogram/reassign-performer
related_endpoints:
  - GET /api/v1/odontogram/performed-treatments
  - PATCH /api/v1/odontogram/treatments/{treatment_id}/performer
  - POST /api/v1/odontogram/treatments/reassign-performer
related_permissions:
  - clinical.performer.reassign
related_paths:
  - backend/app/modules/odontogram/frontend/pages/odontogram/reassign-performer.vue
  - backend/app/modules/odontogram/frontend/components/odontogram/TreatmentEditModal.vue
last_verified_commit: acdbe92a
---

# Reasignar profesional de tratamientos realizados

Pantalla para revisar y corregir el profesional asignado a cada tratamiento o sesión ya realizada. Solo es visible para usuarios con el permiso `clinical.performer.reassign` (por defecto únicamente **Administrador**).

## Filtros y listado

Cada fila corresponde a una entrada del libro de producción (una por sesión en tratamientos multisesión u ortodoncia, y una fila única en tratamientos de una sola vez):

- **Profesional actual**: por defecto muestra *No profesionales / Sin profesional*, e incluye también *Sin profesional*, *Todos* o cualquier profesional activo.
- **Desde / Hasta**: filtra por fecha clínica de realización.
- **Sugerencia (cita del día)**: muestra el profesional de la única cita no cancelada del paciente ese día. Si hubo más de una o ninguna, aparece `—`.

## Aplicar cambios

DentalPin nunca asigna un profesional sin confirmación explícita:

1. Marca las filas que quieras corregir.
2. Usa **Aplicar sugerencias** para asignar a las filas marcadas que tengan sugerencia el profesional propuesto (las filas sin sugerencia quedan sin cambios), o elige un profesional manualmente y pulsa **Asignar profesional**.
3. Confirma el recuento en el diálogo. El lote se aplica en modalidad todo o nada (máximo 200 filas), actualiza el libro de producción y el informe por profesional, y registra el rastro en la línea de tiempo del paciente.

![Lista en bloque para reasignar profesional con sugerencias de cita del día](../../../../screenshots/odontogram/reasignar-profesional.png)
