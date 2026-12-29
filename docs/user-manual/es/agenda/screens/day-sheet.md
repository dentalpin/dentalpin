---
module: agenda
screen: day-sheet
route: /appointments/day-sheet
related_endpoints:
  - GET /api/v1/agenda/day-sheet
  - GET /api/v1/agenda/day-sheet.pdf
  - GET /api/v1/agenda/day-sheet/fields
related_permissions:
  - agenda.appointments.read
  - clinical_notes.notes.read
  - odontogram.read
  - orthodontics.cases.read
related_paths:
  - backend/app/modules/agenda/frontend/pages/appointments/day-sheet.vue
  - backend/app/modules/agenda/day_sheet.py
  - backend/app/modules/agenda/day_sheet_pdf.py
  - backend/app/modules/agenda/router.py
last_verified_commit: 1eaf1b86
---

# Listado del día

Hoja imprimible con las citas de un profesional en un día, para entregarla antes de empezar la jornada. Se abre desde **Listado del día** en la cabecera de la agenda.

## Cómo usarlo

1. Elige el **profesional** (o *Todos*, una hoja por profesional) y el **día**; las flechas mueven de día en día.
2. Elige el **contenido**: *Solo agenda* (hora, paciente, tratamiento programado) o *Preparación*, o marca los bloques uno a uno: tratamiento programado (marcado por defecto; desmárcalo para quitar la columna), notas de la cita, último tratamiento, cuota de ortodoncia.
3. Revisa la vista previa y pulsa **Imprimir / guardar PDF**.

## Qué muestra cada bloque

- **Notas de la cita** — solo las notas clínicas de esa cita (hasta 2, abreviadas). Las notas de tratamiento y del paciente no se imprimen nunca.
- **Último tratamiento** — los últimos tratamientos realizados en un día anterior (hasta 3). Lleva * si el dato es importado, por lo que es aproximado.
- **Cuota de ortodoncia** — p. ej. *9 de 18 hechas (toca la 10)*, solo si el caso de ortodoncia está vinculado a su línea del plan.

Un bloque aparece desactivado, con el motivo, si tu rol no tiene su permiso. Las citas canceladas no salen y se muestran los huecos de 15 minutos o más.

## Cabecera

La hoja no es una factura: la cabecera lleva solo el logo de la clínica (o su nombre si no hay logo), con el profesional y el día. Sin datos fiscales, dirección ni contacto, y no se imprime el gabinete.

## Privacidad

La hoja contiene datos de salud: cada página lleva el aviso **Confidencial** y el cierre indica quién la imprimió y cuándo. Si el módulo *Registro de actividad* está instalado, cada impresión queda anotada allí (quién, día, profesional y bloques; sin datos del paciente).
