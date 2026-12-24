---
module: notifications
screen: notification_templates
route: /settings/communications/templates
related_endpoints:
  - GET /api/v1/notifications/templates/editor/{template_key}
  - POST /api/v1/notifications/templates/editor/{template_key}/preview
  - PUT /api/v1/notifications/templates/editor/{template_key}
  - DELETE /api/v1/notifications/templates/editor/{template_key}
related_permissions:
  - notifications.templates.read
  - notifications.templates.write
related_paths:
  - backend/app/modules/notifications/frontend/components/settings/NotificationTemplatesPage.vue
last_verified_commit: c2ec538
screenshots:
  - notifications/notification-templates-email.png
  - notifications/notification-templates-whatsapp.png
---

# Plantillas de notificaciones

Abre **Ajustes → Notificaciones → Plantillas**. Selecciona el tipo de
mensaje, el canal y el idioma de la plantilla. El estado indica si esa
variante usa un texto de la clínica, un texto por defecto o si carece de
texto de sistema.

- **Correo electrónico** permite editar el asunto, el cuerpo HTML y un
  texto sin formato opcional. Cuando la reserva online está activa, la lista de tipos incluye también **Solicitud online: confirmar por email**, **Solicitud online: rechazada** y **Solicitud online confirmada (personal)** (solo correo electrónico).
- **WhatsApp** permite editar texto sin formato cuando la clínica usa el
  adaptador manual. Las plantillas aprobadas se gestionan en los ajustes
  del proveedor.
- **SMS y Push web** muestran el texto en modo de solo lectura. Su texto de serie existe en español e inglés; en cualquier otro idioma el paciente recibe el texto en inglés.

La dirección de la clínica aparece en una línea. Se omiten las partes que falten.

Una variante de correo sin personalizar abre con el asunto y el contenido HTML de sistema listos para editar; no se guarda hasta que hagas un cambio y pulses **Guardar**. WhatsApp manual muestra también el texto de sistema cuando existe. El contenido del correo se inserta en el diseño de la clínica, con cabecera, pie y estilos. Los documentos HTML completos guardados anteriormente conservan su propio diseño.

El botón **+** añade automáticamente la condición de una variable opcional. Si falta el dato, esa parte del mensaje queda en blanco.

Pulsa una variable para insertarla en el último campo seleccionado. Puedes
omitir los valores opcionales en la vista previa para comprobar cómo queda el
mensaje cuando faltan datos. La vista previa usa ejemplos ficticios. Haz
scroll dentro de la vista previa del correo para verlo entero, o pulsa
**Ampliar** para abrirlo a pantalla completa. Guarda
cuando el texto esté listo. Los errores de sintaxis y de variables aparecen
junto al campo correspondiente.

En el correo, para quitar un texto de la clínica, pulsa **Volver al texto por defecto**
y confirma. Los mapeos del proveedor se conservan.

En WhatsApp manual, pulsa **Volver al texto por defecto** y confirma para guardar el texto de serie del mensaje en el idioma seleccionado. Funciona incluso si el texto está vacío o contiene errores. Si falla el guardado, se conserva la última versión guardada. Los mapeos del proveedor y los borradores ya preparados se mantienen.

La vista previa del correo incluye el logo y el color guardados en [Ajustes de notificaciones](settings_notifications.md). Restaurar el texto de una plantilla conserva el diseño.

## Permisos

- `notifications.templates.read` permite consultar y previsualizar.
- `notifications.templates.write` permite guardar y restaurar.
