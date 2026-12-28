---
module: notifications
screen: messages
route: /messages
related_endpoints:
  - GET /api/v1/notifications/logs
  - GET /api/v1/notifications/logs/summary
  - GET /api/v1/notifications/logs/failed-count
  - GET /api/v1/notifications/messages/{message_id}
  - POST /api/v1/notifications/messages/{message_id}/retry
  - POST /api/v1/notifications/messages/{message_id}/cancel
  - GET /api/v1/notifications/patients/{patient_id}/consent-status
related_permissions:
  - notifications.logs.read
  - notifications.logs.manage
  - notifications.preferences.read
related_paths:
  - backend/app/modules/notifications/frontend/pages/messages.vue
  - backend/app/modules/notifications/frontend/components/messages/MessagesLogView.vue
  - backend/app/modules/notifications/frontend/components/messages/PatientMessagesTab.vue
  - backend/app/modules/notifications/frontend/components/messages/PatientConsentStatusCard.vue
  - backend/app/modules/notifications/frontend/components/messages/MessagesRolePermissionsCard.vue
  - backend/app/modules/notifications/frontend/components/timeline/CommunicationMessageDetail.vue
last_verified_commit: 5103972fc
---

# Mensajes

La pantalla **Mensajes** (`/messages`) centraliza el historial de mensajes salientes de la clínica por correo electrónico, WhatsApp, SMS y notificaciones push. La misma tabla y panel lateral están disponibles en la pestaña **Mensajes** de la ficha del paciente (incluyendo respuestas entrantes).

## Cabecera e insignia de navegación

- La barra lateral muestra una insignia numérica con los mensajes **fallidos** de los últimos 7 días.
- La cabecera muestra tres contadores clicables: **Fallidos (últimos 30 días)**, **Pendientes ahora** (`queued`, `sending`, `awaiting_manual` y `failed` a los que aún les quedan reintentos automáticos) y **Omitidos por consentimiento (30 días)**.
- El periodo de 30 días empieza a la medianoche de la clínica de hace 30 días. Al pulsar **Fallidos (últimos 30 días)** u **Omitidos por consentimiento (30 días)** la lista se filtra por ese estado y **Desde** toma el primer día del periodo (y **Hasta** se vacía), de modo que la lista muestra los mensajes que cuenta el contador. Al pulsar **Pendientes ahora** se vacía el rango de fechas, porque ese contador no tiene periodo. Los botones de atajo **Fallidos** / **Pendientes** / **Omitidos por consentimiento** solo cambian el filtro de estado.

## Filtros y tabla

- Filtra por canal, estado (con atajos **Fallidos**, **Pendientes** y **Omitidos por consentimiento**), rango de fechas, tipo de mensaje (plantilla) y búsqueda por paciente o destinatario.
  Escribe `rodriguez` para encontrar los mensajes de Rodríguez.
- Los filtros activos se reflejan en la URL para poder compartir o recargar la vista.
- Cada fila muestra fecha, canal, paciente (enlace a su ficha), destinatario, plantilla, estado con insignia, intentos y origen (evento automático o manual).

## Panel de detalle y estado de consentimientos

Al pulsar una fila se abre el panel lateral compartido con la línea de tiempo del paciente:

- Muestra metadatos, proveedor, historial de tiempos (creado, enviado, entregado, leído), error o motivo concreto de omisión y contenido del mensaje (HTML en iframe aislado o texto).
- Si el usuario tiene `notifications.preferences.read`, muestra el estado de comunicación del paciente por canal (**Permitido**, **Bloqueado por el paciente**, **Sin autorización verificada** o **Sin dato de contacto**), la fecha de alta de WhatsApp/SMS si existe y un enlace a las preferencias del paciente en su ficha resumen.

## Reintentar y cancelar

- **Reintentar** (en mensajes `failed`): vuelve a poner el mensaje en cola (`queued`) con reintento inmediato, reinicia el contador de intentos con registro auditable, limpia los campos `provider_message_id`, `sent_at` y `delivered_at` del intento anterior (evitando que un aviso tardío marque el nuevo envío como entregado) y reevalúa el consentimiento, las bajas, el canal y el estado de la cita (si ahora debe omitirse, pasa a `skipped` con el motivo concreto). Reintentar **no** vuelve a comprobar los ajustes `enabled` ni `auto_send` de la clínica para ese tipo de notificación, ya que es un reenvío manual explícito sobre un mensaje ya generado. Si la fila tenía `sent_at` o `provider_message_id`, o se cerró tras un envío interrumpido (`interrupted while sending; too old to retry`), la pantalla pide confirmación avisando de un posible duplicado.
- **Cancelar** (en mensajes `queued`, `awaiting_manual` o `failed` con reintentos pendientes, `attempts < max_attempts`): marca el mensaje como `skipped` (`cancelled_by_user:`) y deja constancia del usuario en la auditoría.

## Quién puede qué

El bloque plegable **Quién puede qué** (visible solo para administradores) muestra una tabla de solo lectura con los permisos efectivos por rol (`logs.read`, `preferences.read`, `send`, `logs.manage`) y un enlace a la gestión de usuarios y roles.

## Permisos

- `notifications.logs.read` permite acceder a la pantalla, la pestaña del paciente, la insignia de fallidos y el panel de detalle.
- `notifications.logs.manage` permite reintentar mensajes fallidos y cancelar mensajes pendientes (solo administrador por defecto).
- `notifications.preferences.read` permite ver el bloque de estado de consentimientos del paciente.
