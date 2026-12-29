---
module: agenda
screen: list
route: /appointments
related_endpoints:
  - DELETE /api/v1/agenda/appointments/{appointment_id}
  - DELETE /api/v1/agenda/cabinets/{cabinet_id}
  - DELETE /api/v1/agenda/professional-visits/{visit_id}
  - GET /api/v1/agenda/appointments
  - GET /api/v1/agenda/professional-appointment-days
  - GET /api/v1/agenda/professional-visits
  - GET /api/v1/schedules/availability
  - GET /api/v1/agenda/appointments/{appointment_id}
  - GET /api/v1/agenda/appointments/{appointment_id}/cabinet-history
  - GET /api/v1/agenda/appointments/{appointment_id}/check-in-qr
  - GET /api/v1/agenda/appointments/{appointment_id}/transitions
  - GET /api/v1/agenda/cabinets
  - GET /api/v1/agenda/kanban/day
  - PATCH /api/v1/agenda/appointment-treatments/{appointment_treatment_id}
  - PATCH /api/v1/agenda/appointments/{appointment_id}/cabinet
  - POST /api/v1/agenda/appointments
  - POST /api/v1/agenda/appointments/{appointment_id}/check-in-token
  - POST /api/v1/agenda/appointments/{appointment_id}/transitions
  - POST /api/v1/agenda/cabinets
  - POST /api/v1/agenda/public/check-in/{token}
  - PUT /api/v1/agenda/appointments/{appointment_id}
  - PUT /api/v1/agenda/cabinets/{cabinet_id}
  - PUT /api/v1/agenda/professional-visits
related_permissions:
  - agenda.appointments.read
  - schedules.availability.read
  - agenda.appointments.write
  - agenda.cabinets.read
  - agenda.cabinets.write
related_paths:
  - backend/app/modules/agenda/frontend/components/home/UnconfirmedPanel.vue
  - backend/app/modules/agenda/frontend/components/clinical/AgendaDateJump.vue
  - backend/app/modules/agenda/frontend/pages/appointments/index.vue
  - backend/app/modules/agenda/frontend/pages/p/check-in/[token].vue
  - backend/app/modules/agenda/router.py
last_verified_commit: c3c9593e
---

# Citas

Calendario operativo de la clínica. Desde aquí ves las citas de la
semana o el día, las creas arrastrando sobre un hueco libre, las
mueves a otro profesional o gabinete y las haces avanzar por su
flujo (programada → confirmada → en sala → completada → cobrada).

Al abrir la ficha desde una cita, la confirmación de un tratamiento realizado puede sugerir al profesional de esa visita.

**Ir a una fecha.** Pulsa la fecha de la cabecera (semana, día, kanban o la barra de fecha del móvil) para abrir un calendario con atajos —*En 2 semanas*, *En 1 mes*, *En 3 meses*, *En 6 meses*, contados desde hoy— y un mes que empieza en lunes. Un punto marca los días que ya tienen citas (de los profesionales que se están mostrando). Al elegir un día se abre esa fecha en la vista en la que estás; la vista semana muestra la semana que la contiene.

## De un vistazo

- **Cuatro vistas** — semana, día y kanban en escritorio, y una vista
  móvil de un día simplificada en pantallas pequeñas. El selector
  vive en la cabecera, salvo en móvil donde solo existe la vista
  diaria y se oculta el título grande de página para mostrar antes
  las citas. En móvil la cabecera apila la barra de fecha en una sola
  línea con botón **Hoy** visible, la tira semanal de 7 columnas
  (círculo relleno en el día seleccionado, anillo en hoy y punto en
  los días con citas) y un selector compacto de recurso (hoja inferior
  con **Profesionales** y **Gabinetes**) junto a **Buscar hueco**
  (busca hasta 60 días el próximo hueco de 15/30/45/60 min y lo
  resalta para reservar con un toque). Las tarjetas muestran paciente,
  tratamiento y duración omitiendo profesional redundante, gabinete si
  solo hay uno y el estado por defecto *programada*; tocar una cita
  abre una hoja de acciones rápidas (**Llamar**, cambio de estado,
  **Mover**, **Cancelar** con confirmación y **Abrir**). Con el módulo
  WhatsApp manual activo aparece también **Enviar por WhatsApp**: prepara
  un borrador en la bandeja, que solo se abre en WhatsApp si el paciente
  tiene el consentimiento registrado.
  Los huecos cortos (< 30 min) son filas compactas clicables, hoy
  muestra una línea roja de hora actual con desplazamiento automático
  inicial y el deslizamiento horizontal cambia de día. Pulsar sobre
  cualquier cabecera de día en la vista semanal abre directamente ese
  día en la vista diaria.
- **Escala de 15 minutos, guía al pasar el cursor y línea de hora actual** —
  el margen horario etiqueta cada franja de 15 minutos (`10:00` destacado,
  `:15`/`:30`/`:45` atenuados) con líneas diferenciadas para horas, medias
  horas y cuartos. Al pasar el cursor por una fila vacía se resalta la
  franja y su hora exacta. Una línea roja marca la hora actual de la
  clínica y se actualiza cada minuto.
- **Control de zoom** — usa los botones **− / +** de la barra del
  calendario (o `Ctrl`/`Cmd` + rueda del ratón sobre la cuadrícula) para
  alternar entre cuatro alturas de franja (`18`, `28`, `40`, `56` px).
  La preferencia se guarda por navegador.
- **Solapes legibles y densidad adaptable** — las citas solapadas
  mantienen un ancho mínimo; si no caben todas en la columna, las
  restantes se agrupan en una etiqueta **+K** que despliega un listado
  clicable para abrirlas. Las tarjetas cortas o estrechas muestran solo
  hora de inicio y apellido; con espacio suficiente muestran el detalle
  completo.
- **Tarjeta de vista rápida al pasar el cursor** — mantener el cursor
  ~300 ms sobre una cita en la vista semanal o diaria muestra una
  tarjeta flotante de solo lectura con nombre completo y teléfono del
  paciente, horario y duración, profesional, gabinete, estado,
  tratamientos o motivo y las primeras líneas de las notas de la cita
  (cargadas bajo demanda si el usuario tiene permiso). Se oculta al
  arrastrar, redimensionar o hacer scroll, y no se muestra en
  dispositivos táctiles para que el toque abra la cita directamente.
- **Filtros por gabinete y profesional** — chips encima del
  calendario. Las citas sin gabinete asignado **siempre** se ven,
  para que recepción pueda arrastrarlas al gabinete que toque. En la
  vista diaria, deseleccionar un profesional oculta también su
  columna; si no queda ninguno seleccionado vuelven a mostrarse todas.
- **Días de visita de especialistas** — pulsa **Días de visita** en la barra
  de la agenda (requiere `agenda.appointments.write`, incluido para recepción
  y auxiliares) para elegir un profesional y marcar varios días del mes de una
  vez en el mini calendario, con horario y nota opcionales. Un punto relleno
  indica una visita marcada y una barra bajo el número indica que ese
  profesional tiene citas ese día. Ambas marcas usan el color del profesional,
  incluido el seleccionado. `+N` indica que hay más marcas. Pasa el puntero
  por el día para ver los nombres y los recuentos de citas. Los días marcados destacan
  con píldoras sólidas en el color del profesional en las cabeceras de la vista
  semanal, en la columna del profesional en la vista diaria y en la tira de
  días y resumen móvil. Son solo informativos y no bloquean ni abren huecos.
- **Disponibilidad profesional** — las cabeceras semanales y el resumen móvil
  muestran los profesionales disponibles y sus tramos. Al filtrar la semana
  a un profesional, se sombrean sus horas no disponibles. Requiere schedules
  y el permiso `schedules.availability.read`.
- **Horas del calendario** — las vistas semanal y diaria muestran el
  horario de apertura de la clínica. Una cita creada fuera de él añade
  filas, así que el calendario empieza a su hora o termina después;
  con schedules, esas horas extra aparecen sombreadas como cerradas.
- **Gabinetes inactivos** — un gabinete desactivado en Ajustes →
  Gabinetes no se ofrece en el formulario de cita ni tiene chip de
  filtro, salvo que alguna cita del rango cargado siga en él. No se
  puede crear ni mover una cita a un gabinete inactivo; una cita que
  ya está en él se puede abrir, editar y sacar de allí.
- **Drag, resize y arrastre entre días** — arrastra una cita a otra
  hora o profesional para moverla; arrastra su borde inferior para
  cambiarle la duración. Si solapa con otra del mismo profesional o
  gabinete, sale un aviso pero la operación se guarda.
- **Conflictos del backend** — si el servidor rechaza una cita por
  solape (HTTP 409) el calendario refresca la vista y muestra un
  *toast* de error; nada queda inconsistente.
- **Vista kanban del día** — las citas se agrupan por estado
  (programada, confirmada, en sala…). Sirve para que la consulta vea
  de un vistazo qué le toca a continuación.

![Ejemplo sintético de disponibilidad semanal](../../../../screenshots/agenda/availability-week.png)

## Crear una cita

Al abrir la agenda con **Agendar cita** desde la Pacientes por contactar,
la cita se enlaza al recordatorio al guardarla para el mismo paciente.

> Requiere `agenda.appointments.write`.

1. En la vista semanal/diaria, pulsa o arrastra sobre un hueco libre.
   En kanban o móvil, pulsa **Nueva cita** o el botón flotante.
2. Selecciona paciente, motivo y duración. El profesional y el
   gabinete se preseleccionan según el hueco desde el que abriste el
   modal.
3. **Guardar**. Se publica el evento `appointment.scheduled` para que
   módulos como notificaciones puedan enviar la confirmación.

### Vincular tratamientos de un plan

En cuanto seleccionas paciente, el modal ofrece los tratamientos
pendientes de sus planes de tratamiento, para que la cita quede
agendada contra trabajo planificado real y no contra un motivo
escrito a mano.

- Los planes en **borrador**, **pendiente de aceptación** y
  **activo** ofrecen sus tratamientos. Un tratamiento ya realizado, o
  uno de un plan completado o cerrado, no se ofrece.
- Al elegir tratamientos, la duración pasa a ser la suma de sus
  duraciones de catálogo (redondeada a la opción más cercana). Puedes
  cambiarla igualmente.
- Los tratamientos de un plan cuyo presupuesto el paciente todavía no
  ha aceptado llevan la etiqueta **Presupuesto sin aceptar** (icono de
  reloj de arena), tanto en el selector como en la lista de
  seleccionados. Agendarlos está permitido a propósito — las clínicas
  reservan la primera visita mientras el paciente decide — la
  etiqueta está para que recepción sepa que agenda por delante de la
  aceptación.
- El tratamiento solo se puede marcar como **realizado** cuando el
  presupuesto está aceptado y el plan activo; es ahí donde se imputa
  el dinero.
- Si el paciente no tiene ningún plan con tratamientos pendientes, el
  selector lo explica en lugar de mostrar un selector vacío.
- Un tratamiento que se paga en varias cuotas o sesiones (por ejemplo una
  mensualidad de 12 cuotas) muestra el importe de su **siguiente cuota
  pendiente** con la etiqueta *Siguiente cuota: 3 de 12* y el total del
  tratamiento en pequeño. Los tratamientos por etapas con importes
  distintos dicen *Siguiente sesión: 2 de 3* y el nombre de la etapa. La
  etiqueta es la primera pendiente en el momento de marcar el trabajo
  como realizado: marcar completa una sola cuota, y dos citas futuras
  del mismo tratamiento no reservan una cuota cada una. El aviso al
  finalizar la cita indica qué cuota se va a marcar.
- Al elegir otro paciente se quitan los tratamientos seleccionados
  para el anterior, porque son suyos. Si quitas el paciente y vuelves
  a elegir el mismo, se conservan.

## Editar una cita

Abre la cita desde la agenda. Si su duración guardada queda fuera de las
opciones habituales, aparece acompañada de «actual», por ejemplo
**75 min (actual)**. Cambiar de paciente conserva el horario. Elige otra
duración para cambiar la hora de fin.

## Mover o redimensionar

> Requiere `agenda.appointments.write`.

1. Arrastra la tarjeta a otra hora, día o profesional para mover.
   El inicio se ajusta a la cuadrícula de 15 minutos; la cita conserva
   su duración (una visita de 20 minutos sigue durando 20).
2. Arrastra su borde inferior para cambiar la duración.
3. Si la nueva posición solapa con otra cita del mismo profesional o
   gabinete verás un aviso amarillo, pero la cita queda guardada. Si
   el backend rechaza la operación (HTTP 409 por una colisión más
   estricta), la vista se refresca y la cita vuelve a su posición
   original.

## Avanzar el estado

> Requiere `agenda.appointments.write`.

1. Abre la cita pulsando sobre ella.
2. En el panel de **Acciones rápidas** elige la siguiente transición
   disponible: *Confirmar*, *En sala*, *Completar*, *Cancelar*.
3. Al transicionar a **completada** aparece un modal de seguimiento
   con acciones de módulos hermanos (p. ej. *Programar recall*). El
   modal solo se muestra si hay módulos que lo aporten.

## Registro con QR

> Requiere `agenda.appointments.write` para generarlo; escanear no
> necesita cuenta.

1. En una cita programada o confirmada, abre **Acciones rápidas** y
   elige **QR de registro**. Un diálogo muestra el código (válido
   15 minutos) más un enlace copiable.
2. El paciente lo escanea con la cámara del móvil y accede a una
   página pública que lo registra — sin login. Reescanear el mismo
   código simplemente confirma el estado actual.
3. La transición usa la máquina de estados normal, así que el
   calendario, la cronología y los recordatorios se actualizan igual.

## Permisos

| Lo que ves / puedes hacer | Permiso |
|---------------------------|---------|
| Ver calendario, abrir citas, ver historial de gabinete | `agenda.appointments.read` |
| Crear, mover, redimensionar, cancelar, transicionar | `agenda.appointments.write` |
| Ver los gabinetes (chips de filtro) | `agenda.cabinets.read` |
| Editar la nota clínica de la visita | `clinical_notes.notes.write` |

## Resolución de problemas

- **No veo el botón "Nueva cita".** Tu rol no tiene
  `agenda.appointments.write`.
- **No salen profesionales en el filtro.** Aún no hay miembros de la
  clínica con rol clínico activo. Crea o activa profesionales desde
  *Ajustes → Usuarios*.
- **Una cita movida vuelve a su sitio.** El backend rechazó el cambio
  con HTTP 409 (típicamente porque el profesional o el gabinete tiene
  otra cita en esa franja). Mira el *toast* de error y prueba otra
  hora.
- **El calendario solo va de 08:00 a 21:00.** El módulo `schedules`
  no está instalado o no tiene horario configurado; la agenda usa la
  ventana por defecto.

## Confirmar citas desde Inicio

Inicio busca el siguiente día de consulta en los próximos siete días. Si falta el horario o no hay apertura en ese plazo, muestra mañana. Los iconos indican teléfono, email disponible y WhatsApp manual con consentimiento.

Marca filas o usa **Seleccionar todas**, elige una acción y pulsa **Aplicar**. El email pasa a envío inmediato. WhatsApp prepara borradores en la bandeja. El canal de cada paciente sigue la prioridad y las alternativas de los recordatorios automáticos. Las opciones dependen de los permisos y los canales activos. **Marcar como confirmadas** cambia el estado sin enviar mensajes. También puedes pulsar **Confirmar** en una sola fila.

El aviso cuenta las citas preparadas o confirmadas y explica las omisiones. Las omitidas siguen seleccionadas. La preparación no garantiza la entrega. Repetir la acción para la misma cita y hora no crea otro recordatorio.
