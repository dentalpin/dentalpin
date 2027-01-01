---
module: documents
screen: documents
route: /documents
last_verified_commit: 2fff8fb
related_endpoints:
  - GET /api/v1/documents
  - POST /api/v1/documents
  - PATCH /api/v1/documents/{id}
  - DELETE /api/v1/documents/{id}
  - GET /api/v1/documents/consents/signature-status
  - DELETE /api/v1/documents/consents/{document_id}
  - POST /api/v1/documents/generate
  - GET /api/v1/documents/{id}/download
  - GET /api/v1/documents/settings/letterhead
  - PUT /api/v1/documents/settings/letterhead
related_permissions:
  - documents.read
  - documents.write
  - documents.attendance.write
related_paths:
  - backend/app/modules/documents/frontend/pages/documents/index.vue
  - backend/app/modules/documents/frontend/components/DocumentCreateModal.vue
  - backend/app/modules/documents/frontend/components/settings/DocumentsLetterheadPage.vue
  - backend/app/modules/documents/frontend/components/consent/ConsentCard.vue
---

# Documentos

Se encuentra en la entrada lateral **Documentos** (o desde la pestaña
del paciente). La lista muestra todos los documentos generados para
la clínica, ordenados por los más recientes.

## Qué puedes hacer

- **Filtrar** por tipo de documento (receta, certificado, derivación,
  solicitud de radiología) o estado (borrador, generado, archivado).
- **Crear** un nuevo documento — selecciona el paciente (con búsqueda
  en vivo contra el servidor), el tipo, el título y rellena los
  campos específicos de cada tipo.
- **Editar** el título o contenido de un documento (solo borradores).
- **Generar** — renderiza el documento como un PDF con la marca de
  agua de la clínica (nombre, logotipo, dirección, número de
  registro). Un documento generado aparece en la línea de tiempo del
  paciente. Las etiquetas del PDF y su título (*Carta de derivación*,
  *Certificado médico*, …) siguen el idioma en el que estés usando la
  aplicación — los diez, con el árabe y el persa maquetados de derecha
  a izquierda. El texto clínico que hayas escrito se reproduce tal cual;
  no se traduce. El bloque del paciente muestra su documento de
  identidad (p. ej. *DNI 12345678Z*) si está guardado en su ficha; si
  no, la fila no aparece.
- **Descargar** — guarda el PDF generado desde una fila con estado
  `generado`.
- **Archivar** (borrado suave) — oculta el documento de la lista
  activa pero conserva el registro para el histórico.

## Tipos de documento

| Tipo | Descripción |
|---|---|
| **Receta** | Medicamentos con dosis, frecuencia y duración |
| **Certificado médico** | Diagnóstico, descripción, recomendaciones y período de validez (*Válido desde* / *Válido hasta*, ambos opcionales); las fechas indicadas se imprimen en el PDF con el formato de fecha de su idioma |
| **Carta de derivación** | Profesional de destino, especialidad y resumen clínico |
| **Solicitud de radiología** | Tipo de examen, región y pregunta clínica |
| **Informe de necesidad de tratamiento** | Informe breve para el paciente u otro especialista con tratamiento, pieza, motivo clínico, contexto de ortodoncia, firma del profesional con su nº de colegiado y revisión obligatoria antes de emitir el PDF |
| **Informe de tratamientos realizados** | Resumen de tratamientos realizados con fecha, tratamiento y pieza, firma del profesional con su nº de colegiado y revisión obligatoria |
| **Justificante de asistencia** | Certificado sin datos clínicos ni de salud emitido por recepción o el equipo a nombre del paciente o de su acompañante (fecha y horas reales, previstas o solo el día) |

En estos tres documentos el campo **Texto del informe** se rellena solo con una redacción propuesta a partir de los datos; puedes escribir encima lo que quieras. Una vez modificado ya no se actualiza solo, y **Restaurar texto propuesto** vuelve a la redacción automática. El PDF imprime exactamente ese texto (una línea en blanco separa párrafos). En el justificante de asistencia no escribas diagnósticos, tratamientos ni datos de salud.

## Membrete de la clínica

En **Ajustes → Facturación → Membrete de documentos** la clínica
puede sobrescribir la imagen que aparece en los PDF generados: nombre,
dirección, teléfono, correo, número de colegiado/registro y logotipo.
Los campos en blanco usan el perfil de la clínica.

## Quién puede usarlo

Los administradores y los dentistas pueden crear y generar documentos.
Los auxiliares tienen acceso de solo lectura a documentos clínicos y pueden emitir justificantes de asistencia (`documents.attendance.write`).
El rol de recepción (`receptionist`) tiene `documents.attendance.write` para crear, editar borradores, generar y descargar únicamente justificantes de asistencia. Otros roles personalizados pueden recibir estos permisos desde **Ajustes → Roles**. El editor de membrete requiere `admin.clinic.write`.

## Consentimientos informados

Desde la ficha del paciente, selecciona una plantilla de la clínica (las archivadas no se ofrecen) y genera el consentimiento. Las plantillas se crean y editan en **Configuración → Clínico → Plantillas de consentimiento** (ver [Plantillas de consentimiento](./settings_consent-templates.md)); la ficha del paciente enlaza allí a quienes pueden escribir documentos. Abre el enlace en la tablet sin iniciar sesión del personal; caduca a los 30 minutos y admite una firma. El paciente o su representante indica su nombre, relación y documento de identidad (obligatorio para tutor o representante) y dibuja su firma. Descarga el PDF firmado desde la ficha. Para revocar, genera un enlace de revocación y recoge una nueva firma; el consentimiento original se conserva. Las correcciones requieren un nuevo consentimiento.

Mientras no esté firmado, el consentimiento puede editarse, archivarse o generar una vista previa. La vista previa se genera en el idioma de tu interfaz. Al editarlo o archivarlo se invalidan sus enlaces pendientes; tras editarlo, genera un enlace nuevo.

### Eliminar un borrador

Si elegiste una plantilla por error, busca el borrador en la ficha del paciente.
Pulsa **Eliminar** junto a **Archivar**, comprueba el título y confirma.
El consentimiento desaparece de la ficha y de Documentos. Todos sus enlaces
de firma dejan de funcionar, aunque alguien ya los haya abierto. La acción
queda registrada y no se puede deshacer desde la ficha.

Para eliminar necesitas el mismo permiso que para crear consentimientos.
Solo aparece la opción en borradores sin firma, sin revocación y sin PDF,
incluso si están pendientes de firma. Si ya generaste una vista previa,
puedes archivar el consentimiento sin firmar para que siga visible.
