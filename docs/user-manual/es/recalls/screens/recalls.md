---
module: recalls
screen: list
route: /recalls
related_endpoints:
  - DELETE /api/v1/recalls/{recall_id}
  - GET /api/v1/recalls
  - GET /api/v1/recalls/export.csv
  - GET /api/v1/recalls/patients/{patient_id}
  - GET /api/v1/recalls/settings
  - GET /api/v1/recalls/stats/dashboard
  - GET /api/v1/recalls/suggestions/next
  - GET /api/v1/recalls/{recall_id}
  - GET /api/v1/recalls/{recall_id}/attempts
  - PATCH /api/v1/recalls/{recall_id}
  - POST /api/v1/recalls
  - POST /api/v1/recalls/{recall_id}/attempts
  - POST /api/v1/recalls/{recall_id}/cancel
  - POST /api/v1/recalls/{recall_id}/done
  - POST /api/v1/recalls/{recall_id}/link-appointment
  - POST /api/v1/recalls/{recall_id}/snooze
  - PUT /api/v1/recalls/settings
related_permissions:
  - recalls.read
  - recalls.write
  - recalls.delete
related_paths:
  - backend/app/modules/recalls/frontend/pages/recalls/index.vue
  - backend/app/modules/recalls/router.py
last_verified_commit: 2fff8fb8
---

# Lista de llamadas

Cola mensual de pacientes a contactar. Cada fila es un recall: a quién
llamar, por qué motivo, cuándo vence y en qué estado va. Está pensada
para que recepción la trabaje de arriba abajo: pulsar **Llamar**,
registrar el intento, mover el recall al siguiente estado.

## De un vistazo

- **Filtro por mes** — el selector arranca en el mes actual. La cola
  muestra los recalls cuyo `due_month` cae en el mes elegido.
- **Cuatro contadores arriba** — *Vencen esta semana*, *Vencidos*,
  *Programadas este mes*, *Tasa de conversión*. Se recalculan al
  cambiar cualquier filtro. La conversión es citas programadas /
  recalls vencidos del mes. *Vencen esta semana* cuenta los recalls
  abiertos con fecha exacta dentro de la semana actual, de lunes a
  domingo (hora de la clínica); los recalls solo con mes cuentan en el
  mes, no en la semana.
- **Filtros adicionales** — motivo, estado, prioridad y un
  conmutador *Vencidos*. Los filtros van en la URL: puedes guardar o
  compartir el enlace.
- **Estado por defecto:** *pendiente*. Los recalls *hechos*,
  *cancelados* o *necesita revisión* solo aparecen al cambiar el
  filtro de estado.
- **Exclusiones automáticas:** pacientes archivados o con
  `do_not_contact = true` no salen en la cola activa; sus recalls
  pasan a la cola **Necesita revisión**.
- **Exportar a CSV** — botón en la cabecera. Exporta las filas que
  muestra la lista: los mismos filtros, también el paciente cuando la
  lista se abrió desde la ficha de un paciente. La columna
  *professional* lleva el nombre del profesional asignado; motivo,
  prioridad y estado salen en el idioma de la interfaz, como en
  pantalla. El archivo se abre en Excel con las tildes correctas.
- **Páginas de 50** — bajo la lista, *Mostrando X–Y de N* da el total
  del mes y un paginador cambia de página. Al cambiar un filtro o el
  mes se vuelve a la página 1; una acción sobre una fila vuelve a leer
  la página actual, para que un recall que sale del filtro no oculte
  el siguiente.

## Trabajar un recall

> Requiere `recalls.write`.

1. Pulsa **Llamar** en la fila. Se abre un mini-popover con los
   teléfonos del paciente y los botones de resultado.
2. Selecciona el resultado: *No contesta*, *Programada*, *Rechaza*,
   *Hecho*. Cada uno registra un intento y mueve el recall al estado
   correspondiente.
3. Si el paciente acepta una cita, pulsa **Agendar cita** en la fila.
   La agenda se abre con el paciente preseleccionado y, al guardar,
   el recall se enlaza automáticamente y pasa a
   *contactado/programado*.

## Consultar intentos anteriores

> Requiere `recalls.read`.

Cuando un recall tiene intentos, la fila muestra **Intentos (N)**.
Púlsalo para abrir el registro bajo la fila: del más reciente al más
antiguo, cada uno con fecha y hora (hora de la clínica), quién lo
registró, el canal, el resultado y la nota. Al registrar un intento
nuevo desde la fila, el registro abierto se actualiza.

## Posponer o cerrar

> Requiere `recalls.write`.

1. Usa el menú **⋮** de la fila para acciones puntuales:
   - **Snooze N meses** — empuja `due_month` y deja el recall en
     pendiente. Se publica `recall.snoozed`. La nota del aplazamiento se
     añade bajo la fila como `<fecha de la clínica> (<tu nombre>): snoozed +Nmo · <nota>`.
   - **Hecho** — marca como completado. Publica `recall.completed`.
   - **Cancelar** — saca el recall de la cola activa. Publica
     `recall.cancelled`.

## Permisos

| Lo que ves / puedes hacer | Permiso |
|---------------------------|---------|
| Ver lista, contadores y CSV | `recalls.read` |
| Llamar, snoozear, completar, enlazar cita | `recalls.write` |
| Editar ajustes (intervalos por motivo, mapa de categorías) | `recalls.write` |
| Borrar un recall | `recalls.delete` (solo admin por defecto) |

## Resolución de problemas

- **Guardar los ajustes de recalls da un error de intervalo.** Cada
  intervalo debe ser un número entero de meses entre 0 y 60; 0 significa
  que no se sugiere recall para ese motivo.
- **Un paciente con cita ya creada sigue en pendiente.** El auto-enlace
  solo dispara cuando hay **un único** recall activo que coincida. Si
  hay dos o más, enlázalo a mano desde la fila con **Agendar cita**.
- **Un paciente no aparece y debería.** Comprueba que no esté
  archivado o marcado con *No contactar* en su ficha — en ese caso su
  recall se ha movido a **Necesita revisión** (filtro de estado).
  Al restaurar un paciente archivado, esos recalls vuelven a la cola.
- **La conversión sale en cero.** El mes elegido aún no tiene recalls
  vencidos, o todos están aún pendientes.
