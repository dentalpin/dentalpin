---
module: notifications
screen: notifications
route: /settings/notifications
related_endpoints:
  - GET /api/v1/notifications/email-branding
  - POST /api/v1/notifications/email-branding/preview
  - PUT /api/v1/notifications/email-branding
  - DELETE /api/v1/notifications/templates/{template_id}
  - GET /api/v1/notifications/logs
  - GET /api/v1/notifications/preferences/patient/{patient_id}
  - GET /api/v1/notifications/settings
  - GET /api/v1/notifications/smtp-settings
  - GET /api/v1/notifications/templates
  - GET /api/v1/notifications/templates/{template_id}
  - POST /api/v1/notifications/send
  - POST /api/v1/notifications/smtp-settings/test
  - POST /api/v1/notifications/templates
  - POST /api/v1/notifications/test
  - PUT /api/v1/notifications/preferences/patient/{patient_id}
  - PUT /api/v1/notifications/settings
  - PUT /api/v1/notifications/smtp-settings
  - PUT /api/v1/notifications/templates/{template_id}
related_permissions:
  - notifications.templates.read
  - notifications.templates.write
  - notifications.preferences.read
  - notifications.preferences.write
  - notifications.logs.read
  - notifications.send
  - notifications.settings.read
  - notifications.settings.write
screenshots:
  - notifications/email-branding-es.png
related_paths:
  - backend/app/modules/notifications/frontend/components/settings/EmailBranding.vue
  - backend/app/modules/notifications/frontend/pages/settings/notifications.vue
last_verified_commit: dc249aa
---

# Ajustes de notificaciones

## Permisos

- `notifications.templates.read`
- `notifications.templates.write`
- `notifications.preferences.read`
- `notifications.preferences.write`
- `notifications.logs.read`
- `notifications.send`
- `notifications.settings.read`
- `notifications.settings.write`

## Para qué sirve

Configuración de notificaciones de la clínica.

Abre [Plantillas](notification_templates.md) para editar el texto de
correo o WhatsApp manual por tipo de mensaje e idioma.

### Enviar avisos de cita sin consentimiento firmado

Un administrador de la clínica puede activar esta opción en **Canales** y
guardar. Está desactivada por defecto. Se aplica a confirmaciones,
recordatorios y cancelaciones de cita, incluidos los borradores para
WhatsApp manual. Se respetan las bajas y las preferencias de contacto del
paciente. Las plantillas del sistema omiten los tratamientos y las notas.
Los demás tipos de mensajes conservan sus reglas de consentimiento.

### Añadir citas al calendario

En **Canales**, activa **Añadir la cita al calendario desde el correo** y guarda los cambios. La opción está desactivada por defecto para cada clínica.

En confirmaciones y recordatorios, el paciente puede abrir el archivo adjunto `appointment.ics` en Calendario de Apple u Outlook. Las plantillas de sistema también ofrecen un botón para Google Calendar. Al pulsarlo, se comparten con Google el título, la ubicación de la clínica y el horario de la cita. El archivo y el enlace omiten nombres de personas y datos clínicos.

Si usas una plantilla propia, añade el enlace en el cuerpo HTML y protege todo el bloque con la condición siguiente.

```html
{% if calendar_google_url %}
<a href="{{ calendar_google_url }}">Añadir a mi calendario</a>
<p>Para Apple Calendar y Outlook, abre el archivo .ics adjunto.</p>
{% endif %}
```

Al cambiar la hora, envía una nueva confirmación. El correo de cancelación incluye un archivo de cancelación. Las copias importadas y los eventos creados en Google pueden requerir una edición o eliminación manual.

### Incluir el enlace en línea al enviar presupuestos

En **Canales**, **Incluir el enlace en línea al enviar presupuestos** está activado por defecto. Mientras está encendido, los correos de presupuesto conservan el botón para revisar y firmar el presupuesto en línea junto al PDF adjunto, los recordatorios incluyen el enlace y las plantillas de WhatsApp reciben `public_url`.

Desactívalo y guarda los cambios si la dirección de la clínica no se abre desde fuera (por ejemplo, en una red privada). Con el ajuste apagado, `public_url` va vacío en correos de presupuesto, recordatorios, mensajes de WhatsApp, borradores manuales y reintentos, de modo que no llegue ningún enlace roto al paciente tanto con plantillas del sistema como con plantillas propias.

### Diseño de los correos

En **Ajustes → Notificaciones**, busca **Diseño de los correos**, antes
de los ajustes de envío. Esta opción está disponible para administradores.

1. Pulsa **Subir logo** y elige un PNG (.png) o JPEG (.jpg o .jpeg) de hasta
   512 KiB y 1024 × 1024 píxeles. Al guardar, se reduce el logo si hace falta
   para que ocupe poco espacio en el correo. Si dejas el logo en blanco, aparecerá el nombre
   de la clínica.
2. Elige el **Color de acento** con el selector o escribe un código como
   `#00695C`. La cabecera, los botones y los recuadros informativos, como
   «Recuerda», usan ese color con texto blanco o negro según el contraste.
3. Revisa la vista previa con datos ficticios. Comprueba que tu logo
   destaque sobre el fondo elegido. Pulsa **Guardar** en esta tarjeta.

Si tienes acceso a los ajustes de reserva online y ya hay un diseño,
puedes usar **Copiar de la reserva online**. Se copia una sola vez.
Si cambias la página de reservas, vuelve a copiar y guardar el diseño.

La vista previa no envía ningún mensaje. El logo viaja dentro del correo.
Si el destinatario bloquea las imágenes, podrá ver el nombre como texto
alternativo. Para recuperar el diseño azul, pulsa **Restaurar diseño
original** y **Guardar**.

![Vista previa con logo y color de la clínica de ejemplo](../../../../screenshots/notifications/email-branding-es.png)

### Canales (#287)

La tarjeta **Canales** decide por qué vía habla la clínica con los
pacientes:

- **Canal preferido** — Email, WhatsApp o SMS; todos los mensajes
  automáticos (confirmación de cita, recordatorio, bienvenida,
  presupuesto aceptado, …) salen primero por este canal. WhatsApp solo
  se puede elegir cuando la integración de Kapso está conectada; SMS
  solo con un proveedor configurado (Ajustes → Integraciones → SMS).
- **Alternativa** — si el canal preferido no puede entregar (sin
  teléfono, sin plantilla de WhatsApp aprobada), se intenta el otro
  canal configurado en lugar de omitir en silencio.
- **Botones de envío** — qué botones de envío manual muestra el resto
  de la aplicación (cita, presupuesto, factura). Se requiere al menos
  uno.
- **Límite diario de SMS** — máximo de SMS salientes al día por
  clínica (100 por defecto); lo agotado espera al siguiente canal o día.

Si WhatsApp o SMS se desconectó después de elegirlo, la página se abre
con ese canal desmarcado en Botones de envío y, si era el canal
preferido, con Email como canal preferido. Aparece **Guardar** para
guardar el cambio; guardar sigue funcionando.

### Tipos de mensaje

Las descripciones indican cuándo se usa cada mensaje. Consulta **Canales** para ver el canal preferido y la alternativa. El canal utilizado puede variar según el destinatario.

La tabla por tipo controla qué eventos notifican
(activado / envío automático / horas antes). Incluye factura enviada,
recordatorios de presupuesto (7/14 días) y recordatorios de revisión.
Las horas antes del recordatorio deben ser un número entero entre 1 y
168 (una semana); con otro valor el campo muestra un error y no se puede
guardar.


## Antelación del recordatorio

En **Recordatorio de cita**, el modo predeterminado sigue siendo **Horas antes**.
El recordatorio se lee como una frase: **Enviar [número] [hora(s) antes / día(s) laborable(s) antes] a las [hora]**. Para contar solo aperturas, elige **días laborables antes**, indica de 1 a 30 y una hora local de la clínica de la lista (24 h, cada 30 minutos) y guarda los cambios. En este modo, un enlace **Respaldo: N h** bajo la frase abre la antelación en horas que se usa si el calendario deja de estar disponible. Se abre solo cuando el valor guardado no es válido, para poder corregirlo.
Con un día de antelación, si el fin de semana está cerrado, el recordatorio del lunes se prepara el viernes. Se respetan los cierres y horarios especiales.

Si la cita se reserva después de la hora de corte, el recordatorio se prepara en la siguiente pasada del planificador, **aunque sea de noche**, siempre que la cita siga programada o confirmada y aún no haya empezado. Por ejemplo, una cita del lunes reservada el sábado por la noche se procesa esa misma noche. En WhatsApp manual se crea un borrador que el personal debe enviar.

Si el módulo Horarios no está activo o la clínica no tiene turnos semanales, el selector no ofrece los días de consulta. Los recordatorios ya configurados en ese modo usan la antelación en horas y el sistema registra un aviso. Al recuperar el horario, se vuelve al modo guardado salvo que hayas guardado el cambio a horas.

## Recordatorio de revisión

En **Comunicaciones → Notificaciones**, busca **Recordatorio de revisión**.
En **Opciones**, el valor inicial es **Enviar al crearlo**. Para avisar
más cerca de la revisión, selecciona **14 días antes** u otro plazo de
1 a 60 días naturales. Marca **Activa** y **Envío automático** y guarda.

Si la revisión tiene fecha, el plazo se cuenta desde ese día. Si solo
tiene mes, se cuenta desde el día 1. Por ejemplo, para junio sin fecha
concreta, con 14 días de antelación el aviso se prepara el 18 de mayo.
La tarea pasa a las 09:00 de la clínica. Si añades una revisión después
del día previsto, se prepara en la siguiente pasada mientras siga vigente.

El sistema omite las revisiones vencidas. Si el día de aviso ya pasó,
puede prepararlo hasta siete días después. Para una revisión creada
más tarde, los siete días cuentan desde su creación. Cualquier edición reciente,
también un aplazamiento, abre de nuevo esa ventana durante siete días.

Solo avisa por revisiones pendientes o sin respuesta,
sin cita enlazada. Si aplazas la revisión a otro mes, puede volver a avisar.
Para que el paciente reserve por su cuenta, pega el enlace de reservas
en el texto de la [plantilla](notification_templates.md). En WhatsApp
manual, el personal envía el borrador desde la bandeja. Para WhatsApp con
plantilla aprobada, usa una plantilla que no necesite el motivo en los
recordatorios programados.

Si vuelves a **Enviar al crearlo**, las revisiones añadidas durante el
modo programado no reciben retroactivamente un aviso de creación.
