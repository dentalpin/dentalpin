---
module: online_booking
screen: requests
route: /online-booking
related_endpoints:
  - GET /api/v1/online_booking/requests
  - GET /api/v1/online_booking/requests/count
  - GET /api/v1/online_booking/requests/{request_id}/patient-suggestions
  - GET /api/v1/online_booking/requests/{request_id}/free-slots
  - POST /api/v1/online_booking/requests/{request_id}/accept
  - POST /api/v1/online_booking/requests/{request_id}/reject
  - GET /api/v1/settings/{module}
  - PATCH /api/v1/settings/{module}
  - GET /api/v1/online_booking/settings/integration
  - POST /api/v1/online_booking/settings/integration/secret
  - DELETE /api/v1/online_booking/settings/integration/secret
  - GET /api/v1/patients
related_permissions:
  - online_booking.read
  - online_booking.write
  - online_booking.settings
  - agenda.appointments.write
  - patients.read
  - patients.write
  - agenda.appointments.read
  - agenda.cabinets.read
related_paths:
  - backend/app/modules/online_booking/frontend/pages/online-booking/index.vue
last_verified_commit: e49386379
---
# Solicitudes online

Las sugerencias indican si coinciden por correo, teléfono o nombre. La coincidencia por nombre es menos fiable: comprueba la identidad antes de seleccionar. La búsqueda comienza con el nombre de la persona solicitante.

Los campos **Fecha** y **Hora** del formulario de aceptación parten de la franja solicitada, según el reloj de la clínica. Si habéis acordado otra hora con el paciente, cámbiala: la cita se crea a esa hora (debe ser futura), el correo de la cita al paciente la muestra y el formulario indica **Solicitado: ...** con la original. La franja original queda libre. Si la franja solicitada de una solicitud confirmada ya ha pasado, permanece en **Pendientes** durante 7 días con el aviso **La hora solicitada ya ha pasado**; puedes rechazarla o aceptarla indicando una nueva fecha y hora futuras (los campos empiezan vacíos y son obligatorios). Si la nueva hora está ocupada para el profesional o gabinete elegidos, el formulario lo indica y no se crea nada.

El menú muestra el número de solicitudes confirmadas pendientes. Revisa la fecha, el motivo y el estado. Pulsa **Aceptar** en una solicitud confirmada para abrir el formulario. Para crear la cita, revisa el profesional (se preselecciona el de la solicitud si sigue disponible), gabinete opcional y duración (se propone la configurada para el motivo). Selecciona un paciente existente entre las coincidencias de teléfono o email, búscalo, o crea uno revisando los datos prellenados y editables (si solo hay un nombre completo, se divide en el último espacio: lo anterior es el nombre). Pulsa **Crear cita**.

Para rechazarla, escribe un mensaje que se enviará por correo. Si el hueco ya está ocupado, actualiza la lista; si sigue pendiente, recházala y pide al paciente que envíe otra solicitud para el nuevo horario.

Al crear un paciente nuevo, el nombre y los apellidos son obligatorios, igual que en la ficha del paciente. Si el nombre de la solicitud no tiene exactamente dos palabras, queda entero en el nombre, con los apellidos vacíos para que los completes.

Al crear y confirmar una solicitud se comprueban las citas y retenciones del profesional configurado; al aceptarla, las del profesional y el gabinete que elijas. La agenda permite crear o mover citas solapadas; si una cita posterior ocupa el hueco, la siguiente decisión de reserva rechazará el conflicto.

Los administradores pueden abrir **Ajustes de la página pública** para activar la reserva y configurar el profesional responsable, la URL, el intervalo de inicio, la ventana, el aviso mínimo y los motivos con nombre en español e inglés, duración, estado y orden. Desactiva los motivos que ya no ofreces para conservar las solicitudes antiguas. Sube un logo PNG, JPG o WebP de hasta 512 KB y 1024 × 1024 píxeles, sin animación. Se eliminan sus metadatos al guardarlo. Debajo del logo puedes marcar **El logo ya incluye el nombre de la clínica** (apagada de serie y desactivada si no hay logo) para que la página de gestión de cita muestre solo el logo, sin repetir el nombre al lado, y se guarda al pulsar **Guardar**. Indica la URL de la política de privacidad (https) y, si incrustas la página en tu web, las webs autorizadas; la dirección de la página aparece bajo esos campos (más detalles en [Página pública de reserva](booking-page.md)). Guarda antes de pulsar **Ver página pública**. Los festivos y cierres se gestionan en Horarios de la clínica, en Fechas especiales.

En Ajustes, configura las reglas, los márgenes por motivo y los límites diarios, semanales y por contacto. Los límites vacíos no restringen. Los límites y márgenes solo cuentan las solicitudes y citas del profesional responsable. Una reserva aceptada cuenta en el día de su cita: si mueves la visita cuenta en el nuevo día, y si la cancelas o la marcas como no presentada libera la plaza. Elige si preguntar si ya es paciente y si permitir un comentario; el formulario pide no incluir datos médicos. La URL opcional de redirección debe utilizar HTTPS.

Al guardar ajustes, los errores de validación indican el campo afectado. La duración de cada motivo admite hasta 480 minutos.

Al crear un paciente al aceptar una solicitud no se envía el mensaje genérico de bienvenida.

## Historial de solicitudes gestionadas

Sobre la lista, las pestañas **Pendientes**, **Aceptadas**, **Rechazadas** y **Caducadas** filtran las solicitudes. **Pendientes** es la lista descrita arriba. Las demás pestañas son de solo lectura y muestran primero la decisión más reciente, con el horario, la fecha de la decisión, quién la tomó y, en las rechazadas, el mensaje enviado. Una solicitud aceptada enlaza con su cita en la agenda (el enlace falta si la cita se eliminó después). **Caducadas** reúne las solicitudes que el paciente no confirmó a tiempo y las confirmadas que nadie decidió en los 7 días posteriores a la hora solicitada; no tienen responsable de la decisión. El historial sigue la retención de datos: las solicitudes rechazadas y caducadas se eliminan 30 días después de la decisión y las aceptadas pierden nombre, correo, teléfono y comentario a los 90 días, y se muestran como «Datos de contacto eliminados».

## Avisar al personal por correo

En **Ajustes de la página pública**, busca **Avisar de nuevas solicitudes a**. Pulsa **Añadir correo** por cada dirección del personal autorizado (hasta diez) y guarda los cambios. Las direcciones repetidas se guardan una sola vez. Para desactivar los avisos, elimina todas las direcciones con el icono de papelera y guarda.

El aviso se envía cuando el paciente confirma por correo o de inmediato si la confirmación está desactivada. Cada destinatario recibe un correo independiente con fecha, hora, motivo, profesional y un enlace a la bandeja. Abre el enlace e inicia sesión en la clínica para aceptar o rechazar la solicitud. El correo omite los datos de contacto, el nombre y el comentario del paciente. Puedes editar **Solicitud online confirmada (personal)** en las plantillas de correo de Notificaciones.

## Confirmación por correo

En **Ajustes de la página pública**, **Pedir confirmación por email** está activado por defecto. El enlace dura 10 minutos. Puedes elegir entre 10 y 1440 minutos (24 horas) y guardar. El nuevo plazo se aplica a las siguientes solicitudes.

Si desmarcas la opción y guardas, cada solicitud nueva llega como **Confirmada** y retiene el hueco hasta que decidas o llegue la hora solicitada. Pasada esa hora, tienes siete días para rechazar la solicitud o aceptarla para una hora futura. El correo del paciente queda sin verificar. Revisa sus datos antes de crear la cita. En **Notificaciones → Plantillas**, selecciona el canal de correo y **Solicitud online recibida** para editar el acuse en español o inglés. Si el sistema omite el correo de resumen, la solicitud llega igualmente a la bandeja y se intenta avisar al personal configurado.

## Solicitudes tomadas por teléfono o chat

Si la clínica usa un asistente telefónico, un chat o un centro de llamadas conectado a DentalPin, las solicitudes que recoge llegan a esta misma lista con la etiqueta **Teléfono**, **Chat** u **Otro canal** junto al estado. La persona ya eligió la hora con el asistente, así que la solicitud llega confirmada y reserva la franja. Acéptala o recházala como las demás.

Estas solicitudes no suelen traer correo. Busca al paciente por el teléfono o créalo. Si rechazas una solicitud sin correo, el mensaje se guarda pero no se envía: llama a la persona para avisarla.

Para conectar una integración, un administrador abre **Ajustes de la página pública**, guarda los ajustes si nunca se habían guardado y, en **Solicitudes de integraciones**, pulsa **Generar secreto**. Copia el secreto en ese momento: solo se muestra una vez. Entrega al proveedor de la integración el secreto y la **Dirección para la integración** por un canal seguro, nunca por correo o chat ordinarios. La integración sigue las mismas reglas que la página pública: reserva activada, motivos de visita, límites y horas libres.

**Sustituir secreto** crea uno nuevo y el anterior deja de funcionar de inmediato; úsalo si el secreto ha podido filtrarse o al cambiar de proveedor. **Cerrar acceso** impide que la integración envíe solicitudes; las ya recibidas siguen en la lista. DentalPin no guarda quién cambia el secreto ni cuándo: anótalo aparte si lo necesitas.

Estas solicitudes no pasan por la página pública ni por su enlace de privacidad. Acuerda con el proveedor de la integración que informe a la persona, durante la llamada o el chat, de quién recoge sus datos y para qué.

El formulario también muestra un calendario mensual con las horas libres del profesional elegido: los días con huecos salen en verde y los cerrados, apagados. Elige un día y una hora para rellenar Fecha y Hora (siguen siendo editables).


En los ajustes de reservas online, **Hora límite para reservar online** permite fijar un límite opcional para cada día. Los huecos que empiezan exactamente a esa hora siguen disponibles, incluso para citas largas. La clínica puede seguir citando más tarde. Elige **Sin límite** para quitar un límite y guarda los cambios.
