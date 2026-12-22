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
related_permissions:
  - notifications.logs.read
  - notifications.logs.manage
related_paths:
  - backend/app/modules/notifications/frontend/pages/messages.vue
  - backend/app/modules/notifications/frontend/components/messages/MessagesLogView.vue
  - backend/app/modules/notifications/frontend/components/timeline/CommunicationMessageDetail.vue
last_verified_commit: c2ec538
---

# Mensajes

La pantalla **Mensajes** (`/messages`) centraliza el historial de mensajes salientes de la clínica por correo electrónico, WhatsApp, SMS y notificaciones push.

## Cabecera e insignia de navegación

- La barra lateral muestra una insignia numérica con los mensajes **fallidos** de los últimos 7 días.
- La cabecera muestra tres contadores clicables: **Fallidos (últimos 30 días)**, **Pendientes ahora** (`queued`, `sending`, `awaiting_manual`) y **Omitidos por consentimiento (30 días)**.

## Filtros y tabla

- Filtra por canal, estado (con atajos **Fallidos**, **Pendientes** y **Omitidos por consentimiento**), rango de fechas, tipo de mensaje (plantilla) y búsqueda por paciente o destinatario.
- Los filtros activos se reflejan en la URL para poder compartir o recargar la vista.
- Cada fila muestra fecha, canal, paciente (enlace a su ficha), destinatario, plantilla, estado con insignia, intentos y origen (evento automático o manual).

## Panel de detalle

Al pulsar una fila se abre el panel lateral compartido con la línea de tiempo del paciente:

- Muestra metadatos, proveedor, historial de tiempos (creado, enviado, entregado, leído), error o motivo concreto de omisión y contenido del mensaje (HTML en iframe aislado o texto).

## Reintentar y cancelar

- **Reintentar** (en mensajes `failed`): vuelve a poner el mensaje en cola (`queued`) con reintento inmediato, reseteando el contador de intentos de forma auditable y respetando las reglas actuales de consentimiento y del gateway (si ahora debe omitirse, pasa a `skipped` con el motivo concreto).
- **Cancelar** (en mensajes `queued` o `awaiting_manual`): marca el mensaje como `skipped` indicando el usuario que lo canceló.

## Permisos

- `notifications.logs.read` permite acceder a la pantalla, la insignia de fallidos y el panel de detalle.
- `notifications.logs.manage` permite reintentar mensajes fallidos y cancelar mensajes pendientes (solo administrador por defecto).
