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
last_verified_commit: 0000000
---

# Pacientes por contactar

Cola mensual de pacientes a contactar. Cada fila es un recall: a quién
contactar, por qué motivo, cuándo vence y en qué estado va. Está pensada
para que recepción la trabaje de arriba abajo: pulsar **Llamar**,
registrar el contacto, mover el recall al siguiente estado.


![Tarjetas y semana entre meses, con datos ficticios](../../../../screenshots/recalls/contact-cards-desktop.png)

![Vista móvil con datos ficticios](../../../../screenshots/recalls/contact-cards-mobile.png)

## De un vistazo

- **Por contactar** es la vista inicial. Incluye *Pendiente* y *No contesta*.
  Si apuntaste *Cita agendada* y venció el recordatorio sin cita
  enlazada, vuelve a aparecer aquí. Elige *Rechazado* en **Estado** para consultar las negativas. Usa
  *Todos* para ver todos los estados.
- **Mes** empieza en el mes actual. Elige **Todos los meses** para
  quitar el filtro. **Mostrar atrasados** ignora el mes elegido y
  muestra **Todos los meses** y reúne los contactos vencidos.
  Al apagarlo recuperas el mes que tenías seleccionado.
- Las cuatro tarjetas son botones: **Esta semana**, **Este mes**, **Atrasados** y **Próximo mes**. Puedes activarlas con Tab y Enter o Espacio. La seleccionada queda marcada. Cada número es el total de la lista que abre, siempre **Por contactar**. Al pulsarlas se limpian motivo, prioridad, paciente y cualquier filtro incompatible; cambiar un filtro a mano desmarca la tarjeta.
- **Esta semana**, con subtítulo **con día concreto**, usa solo fechas exactas de lunes a domingo en la zona horaria de la clínica. Puede cruzar de mes y de año. Un registro sin día nunca entra aquí.
- **Este mes**, con subtítulo **incluye sin día**, reúne el mes actual completo. **Próximo mes** usa el siguiente mes. Las filas sin fecha exacta dicen, por ejemplo, **ene, sin día**.
- **Atrasados** mantiene la regla anterior: meses ya terminados o una fecha exacta anterior a hoy, también del mes actual.
- **Conversión de &lt;mes&gt;: 33 %** aparece bajo las tarjetas; **–** significa que no hay contactos en ese mes. Divide los citados o completados entre los recordatorios contactados del mes seleccionado, o del mes actual si no hay mes o se muestran atrasados. Cada recordatorio cuenta una vez. Un cierre manual necesita un contacto registrado o una cita enlazada. Los citados vencidos sin enlace siguen contando como contactos sin conversión.
- Para consultar **Citados este mes**, elige el estado **Citado** y el mes actual.
- **Mostrar completados** está junto a **Estado**, apagado al entrar. Solo se puede usar con **Todos**: apagado oculta *Completado* y *Cancelado*, pero conserva *Rechazado*. Un estado concreto manda y desactiva el interruptor. La URL guarda `closed=1` cuando está encendido.
- Desde **Ver todos** en la ficha se abre el historial de ese paciente: todos los meses, todos los estados y completados visibles, también si está archivado o tiene **No contactar**. Esto permite consultar el historial; sus botones de contacto siguen bloqueados cuando corresponde.
- **Motivo**, **Estado** y **Prioridad** permiten acotar la lista.
  Los filtros se guardan en la URL para compartirla.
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
  de la lista y un paginador cambia de página. Al cambiar un filtro o el
  mes se vuelve a la página 1; una acción sobre una fila vuelve a leer
  la página actual, para que un recall que sale del filtro no oculte
  el siguiente.

## Trabajar un recall

> Requiere `recalls.write`.

1. Pulsa **Llamar** para abrir el teléfono del dispositivo. Usa el
   botón **No contesta** para registrar ese resultado en un toque.
2. En **Registrar contacto**, elige el canal y el resultado. Si has
   acordado una cita, puedes anotar **Cita agendada** antes o después
   de crearla. La fila muestra la fecha y el resultado del último intento.
3. Pulsa **Agendar cita** para abrir la agenda con el paciente y el
   recordatorio seleccionados. Al guardar verás **Cita enlazada**. Si ya
   anotaste *Cita agendada*, puedes encontrarla con el filtro *Citado*.
4. Si creas la cita directamente en la agenda, el enlace automático
   requiere un único recordatorio compatible sin cita, incluido uno
   marcado como *Citado*. El motivo de la cita puede ser distinto.
   Al completar la cita pasa a *Hecho*. Si la
   cancelas, vuelve a *Pendiente* y aparece en **Por contactar**.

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
  hay dos o más, selecciona el recordatorio antes de crear la cita.
- **Un paciente no aparece y debería.** Comprueba que no esté
  archivado o marcado con *No contactar* en su ficha — en ese caso su
  recall se ha movido a **Necesita revisión** (filtro de estado).
  Al restaurar un paciente archivado, esos recalls vuelven a la cola.
- **Conversión muestra «–».** En ese mes todavía no hay recordatorios
  contactados. Si hubo intentos sin citas ni cierres, verás **0 %**.
