---
module: reports
screen: reassign-performer
route: /reports/reassign-performer
related_endpoints:
  - GET /api/v1/reports/performed-treatments
  - POST /api/v1/reports/treatments/reassign-performer
related_permissions:
  - reports.production.reassign_performer
related_paths:
  - backend/app/modules/reports/frontend/pages/reports/reassign-performer.vue
last_verified_commit: 0000000
---

# Reasignar profesional de tratamientos realizados

Pantalla para revisar y corregir el profesional asignado a cada tratamiento o sesión ya realizada. Solo es visible para usuarios con el permiso `reports.production.reassign_performer` (por defecto únicamente **Administrador**).

Abre **Informes** y pulsa **Reasignar profesional**, junto al resto de informes, bajo la cabecera.

## Filtros y listado

Cada fila corresponde a una entrada del libro de producción (una por sesión en tratamientos multisesión u ortodoncia, y una fila única en tratamientos de una sola vez):

- **Profesional actual**: por defecto muestra *No profesionales / Sin profesional*, e incluye también *Sin profesional*, *Todos* o cualquier profesional activo.
- **Paciente** permite buscar por nombre si tienes permiso de lectura de pacientes.
- **Desde / Hasta**: filtra por fecha clínica de realización.
- **Sugerencia (cita del día)**: muestra el profesional de la única cita no cancelada del paciente ese día. Si hubo más de una o ninguna, aparece `—`.

## Aplicar cambios

DentalPin nunca asigna un profesional sin confirmación explícita:

1. Marca las filas que quieras corregir.
2. Usa **Aplicar sugerencias** para asignar a las filas marcadas que tengan sugerencia el profesional propuesto (las filas sin sugerencia quedan sin cambios), o elige un profesional manualmente y pulsa **Asignar profesional**.
3. Confirma el recuento en el diálogo. El lote se aplica en modalidad todo o nada (máximo 200 filas), actualiza el libro de producción y el informe por profesional, y registra el rastro en la línea de tiempo del paciente.

Al corregir una sesión, solo cambia el profesional de ese asiento. Al corregir un tratamiento, cambia el profesional del tratamiento y de su asiento sin sesión. Los importes se conservan.

![Dos filas seleccionadas con sugerencias de citas distintas](../../../../screenshots/reports/reassign-performer-es.png)
