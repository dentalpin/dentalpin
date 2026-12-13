---
module: notifications
screen: notifications
route: /settings/notifications
related_endpoints:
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
related_paths:
  - backend/app/modules/notifications/frontend/pages/settings/notifications.vue
last_verified_commit: 0f9f943
---

# /settings/notifications

> _Esqueleto generado automáticamente — reemplazar con documentación real cuando se toque este módulo._

_Pantalla `/settings/notifications` del módulo `notifications`._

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

La tabla por tipo controla qué eventos notifican
(activado / envío automático / horas antes). Incluye factura enviada,
recordatorios de presupuesto (7/14 días) y recordatorios de revisión.
Las horas antes del recordatorio deben ser un número entero entre 1 y
168 (una semana); con otro valor el campo muestra un error y no se puede
guardar.


## Antelación del recordatorio

En **Recordatorio de cita**, el modo predeterminado sigue siendo **Horas antes**.
Para contar solo aperturas, elige **Días de consulta antes**, indica de 1 a 30 días y una hora local de la clínica y guarda los cambios.
Con un día de antelación, si el fin de semana está cerrado, el recordatorio del lunes se prepara el viernes. Se respetan los cierres y horarios especiales.

Si la cita se reserva después de la hora de corte, el recordatorio se prepara en la siguiente pasada del planificador, **aunque sea de noche**, siempre que la cita siga pendiente y aún no haya empezado. Por ejemplo, una cita del lunes reservada el sábado por la noche se procesa esa misma noche. En WhatsApp manual se crea un borrador que el personal debe enviar.

Si el módulo Horarios no está activo o la clínica no tiene turnos semanales, el selector no ofrece los días de consulta. Los recordatorios ya configurados en ese modo usan la antelación en horas y el sistema registra un aviso. Al recuperar el horario, se vuelve al modo guardado salvo que hayas guardado el cambio a horas.
