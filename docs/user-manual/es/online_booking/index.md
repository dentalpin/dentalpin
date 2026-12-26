---
last_verified_commit: 0000000
---
# Solicitudes de reserva online

La reserva online debe activarse por un administrador y requiere correo configurado y una página pública de confirmación. La disponibilidad sigue el horario del profesional elegido en la configuración; las citas de otros profesionales no la bloquean. Si ese profesional se desactiva o se retira de la clínica, la página pública deja de ofrecer horas y de aceptar solicitudes hasta que un administrador elija un profesional activo. La reserva siempre se puede desactivar; el profesional retirado se quita entonces de la configuración. Por defecto, el paciente confirma la solicitud por correo. La clínica puede omitir ese paso. En ambos casos, recepción decide si acepta o rechaza la solicitud.

Una solicitud confirmada retiene el hueco hasta que recepción decide o empieza la hora solicitada. Antes de aceptar, el sistema vuelve a comprobar las citas; si existe un conflicto, muestra un error para que recepción lo resuelva. Las solicitudes rechazadas o caducadas se eliminan tras 30 días; los datos de contacto de las aceptadas se borran tras 90 días.

La página pública ([página de reserva](screens/booking-page.md)) forma parte de DentalPin en `/p/booking/<id de la clínica>`; enlázala o incrústala en tu web con un iframe. Permite elegir motivo y hueco, introducir datos de contacto y superar ALTCHA. Si la clínica pide confirmación, el enlace recibido exige pulsar «Confirmar solicitud»; abrirlo no crea ni confirma una cita.

El calendario destaca solo los días con huecos y permite avanzar por semanas. El teléfono y el correo son obligatorios. El personal autorizado puede cambiar el logotipo, color, textos, URL de la política de privacidad y las webs autorizadas a incrustar la página desde «Ajustes de la página pública».

La página pública identifica la clínica en el título y el texto alternativo del logo, y explica cuándo debe aceptarse la política de privacidad.

La página de reserva puede publicarse en un nombre distinto al de la aplicación del personal. Configura el proxy público para servir la página y dirigir las rutas públicas de reserva a la API en ese mismo nombre; consulta la lista exacta de rutas con la persona administradora. Tanto Caddy en un único origen como el proxy opcional de Nuxt admiten esta configuración. No es necesario añadir el nombre público de reserva a los orígenes CORS de la API.

**Despliegues existentes con hosts separados:** ahora la reserva necesita que el host de la página dirija las rutas públicas de reserva a la API, o que el frontend active `NUXT_API_PROXY=true` con `NUXT_API_BASE_URL_SERVER` apuntando al backend accesible. Consulta la guía de operaciones antes de actualizar.

### Iframe adaptable

Autoriza el origen anfitrión en los ajustes de reserva. La página anfitriona puede ajustar el iframe verificando el origen y el emisor:

```html
<iframe id="booking" src="https://booking.example/p/booking/CLINIC_UUID" title="Reservar una cita"></iframe>
<script>
const frame = document.querySelector('#booking');
window.addEventListener('message', (event) => {
  if (event.origin !== 'https://booking.example' || event.source !== frame.contentWindow) return;
  if (event.data?.type === 'dentalpin:booking:height' && Number.isFinite(event.data.height))
    frame.style.height = `${event.data.height}px`;
});
</script>
```

La página anfitriona debe enviar un referrer que incluya su origen; sin él o si no está autorizado, no se envía la altura. HTTP local solo se admite en desarrollo.

Los pacientes también pueden cancelar o cambiar su cita desde los botones de los emails de cita ([gestionar la cita](screens/manage-appointment.md)); viene desactivado.
