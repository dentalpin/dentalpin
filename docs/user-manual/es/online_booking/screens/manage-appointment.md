---
module: online_booking
screen: manage-appointment
route: /p/booking/manage/[clinicId]
related_endpoints:
  - POST /api/v1/online_booking/public/{clinic_id}/appointment/meta
  - POST /api/v1/online_booking/public/{clinic_id}/appointment/cancel
  - POST /api/v1/online_booking/public/{clinic_id}/appointment/change
related_permissions: []
related_paths:
  - backend/app/modules/online_booking/frontend/pages/p/booking/manage/[clinicId].vue
  - backend/app/modules/online_booking/frontend/composables/usePublicBooking.ts
  - backend/app/modules/agenda/ics.py
  - backend/app/modules/online_booking/manage.py
last_verified_commit: 06fcc14e
---
# Gestionar la cita (enlace del paciente)

El paciente llega a esta página desde los botones **Cancelar** y **Cambiar** de los emails de confirmación y recordatorio, cuando activas la opción en [Solicitudes online](requests.md) › Ajustes de la página pública › **Permitir cancelar o cambiar desde los emails de cita**. Viene desactivada: con ella apagada, los emails no llevan botones y la página no existe.

La dirección es `https://<tu-dirección-de-dentalpin>/p/booking/manage/<id de la clínica>#t=<token firmado>`. El token es de una sola cita y va detrás del `#`, por lo que nunca llega a servidores ni registros.

## Qué ve el paciente

- Solo la **fecha, la hora, el nombre, la dirección y el teléfono de la clínica**. Nunca el tratamiento, el profesional, el gabinete, las notas ni datos del paciente. Si subes un logo horizontal que ya incluye el nombre y marcas **El logo ya incluye el nombre de la clínica** en los ajustes, se muestra solo el logo con el nombre de la clínica en su texto alternativo (`alt`); si no hay logo o la imagen no carga, se muestra el nombre.
- **Añadir a mi calendario** aparece si la clínica activa el calendario de citas en **Ajustes › Comunicaciones**. El paciente puede abrir **Google Calendar** o descargar `appointment.ics` para Apple Calendar u Outlook. Al cambiar el idioma de la página, cambia también el título de la cita en el calendario. El archivo corresponde al mismo evento que el adjunto del email, de modo que el calendario puede reconocer una cancelación posterior. El bloque sigue disponible dentro del plazo de aviso mínimo y se oculta si el enlace es inválido o la cita está cancelada o ya pasó.
- **Cancelar:** abrir el enlace nunca cancela nada. El paciente debe pulsar **Sí, cancelar mi cita**. La cita se cancela, se envía el email de cancelación de siempre (que además quita el evento de su calendario si usas adjuntos de calendario) y el historial de la cita anota «cancelada por el paciente desde el enlace».
- **Elegir otra hora:** enseña tus horas libres (las mismas reglas que la página de reservas). El paciente elige una y pulsa **Solicitar esta hora**. La cita actual **sigue vigente** hasta que recepción acepte la nueva.
- Si la cita está más cerca que el **aviso mínimo** (24 horas por defecto), la página muestra el teléfono de la clínica. Lo mismo ocurre con «Cambiar» cuando la cita es con un profesional distinto del configurado para la reserva online.
- **Recordatorios y valores por defecto:** el email de recordatorio solo incluye los botones **Cancelar** y **Cambiar** si se envía con **más antelación** que el aviso mínimo. Como tanto el recordatorio automático como el aviso mínimo vienen en 24 horas por defecto, los recordatorios no llevan botones salvo que envíes el recordatorio con mayor antelación (por ejemplo, 48 horas antes) o reduzcas el aviso mínimo.
- Un enlace caducado, ya usado o de una cita que se movió o canceló muestra un único mensaje genérico de «enlace no válido». Confirmar la cita mantiene válidos los enlaces ya enviados.

## Qué ve recepción

La solicitud aparece en [Solicitudes online](requests.md) marcada como **Cambio de cita**, con la fecha de la cita que sustituye y el paciente ya seleccionado. Al pulsar **Aceptar** se crea la cita nueva y se cancela la antigua en el mismo paso: o se hacen las dos cosas o ninguna. Si recepción elige a **otro paciente** distinto al aceptar la solicitud, se crea la cita nueva para ese paciente y la cita original se queda tal cual (no se cancela automáticamente). El paciente recibe la confirmación de la cita nueva y el aviso de cancelación de la antigua (así su calendario queda bien). Si hay emails de aviso al personal configurados, se avisa como en cualquier solicitud confirmada.

## Puesta en marcha

1. Comprueba que la reserva online está activada y tiene una URL de página pública.
2. En **Solicitudes online › Ajustes de la página pública** marca **Permitir cancelar o cambiar desde los emails de cita** y fija el **Aviso mínimo**. Ten en cuenta que el recordatorio solo lleva botones si se envía con más antelación que este aviso mínimo.
3. El servidor necesita el secreto `APPOINTMENT_LINK_SECRET_KEY` (mínimo 32 caracteres; véase la descripción técnica). Sin él no se generan enlaces y la pantalla de ajustes muestra un aviso cuando la opción está activada.
4. Si publicas la página de reservas con un proxy inverso, permite las rutas nuevas indicadas en la descripción técnica.
