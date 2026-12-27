---
module: documents
screen: documents
route: /documents
last_verified_commit: 0acc5ce2
related_endpoints:
  - GET /api/v1/documents
  - POST /api/v1/documents
  - PATCH /api/v1/documents/{id}
  - DELETE /api/v1/documents/{id}
  - POST /api/v1/documents/consents
  - POST /api/v1/documents/consents/{document_id}/complete
  - GET /api/v1/documents/consents/signature-status
  - DELETE /api/v1/documents/consents/{document_id}
  - POST /api/v1/documents/generate
  - GET /api/v1/documents/{id}/download
  - GET /api/v1/documents/settings/letterhead
  - PUT /api/v1/documents/settings/letterhead
related_permissions:
  - documents.read
  - documents.write
related_paths:
  - backend/app/modules/documents/frontend/pages/documents/index.vue
  - backend/app/modules/documents/frontend/components/DocumentCreateModal.vue
  - backend/app/modules/documents/frontend/components/settings/DocumentsLetterheadPage.vue
  - backend/app/modules/documents/frontend/components/consent/ConsentCard.vue
  - backend/app/modules/documents/frontend/components/consent/ConsentProfessionalSelect.vue
  - backend/app/modules/documents/frontend/components/consent/ConsentReadinessPanel.vue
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

## Membrete de la clínica

En **Ajustes → Facturación → Membrete de documentos** la clínica
puede sobrescribir la imagen que aparece en los PDF generados: nombre,
dirección, teléfono, correo, número de colegiado/registro y logotipo.
Los campos en blanco usan el perfil de la clínica.

## Quién puede usarlo

Los administradores y los dentistas pueden crear y generar documentos.
Los auxiliares tienen acceso de solo lectura. Otros roles necesitan
que se les conceda `documents.read` / `.write` explícitamente desde
la interfaz de administración de módulos. El editor de membrete
requiere `admin.clinic.write`.

## Consentimientos informados

Desde la ficha del paciente, selecciona una plantilla de la clínica (las archivadas no se ofrecen) y el **facultativo** responsable (obligatorio; solo aparecen profesionales activos). El selector propone por defecto el profesional de la cita de hoy del paciente, en su defecto el del plan de tratamiento activo, o tu propio usuario si eres profesional, indicando el origen y permitiendo cambiarlo antes de crear.

Al pulsar **Crear consentimiento**, se genera el borrador y se comprueban los datos que la plantilla utiliza (DNI/documento, fecha de nacimiento y teléfono del paciente, y número de colegiado del facultativo). Si falta alguno, se abre el panel **Antes de firmar** para completarlos en el momento (con la opción de guardar los datos del paciente en su ficha si tienes permiso `patients.write`; el número de colegiado se aplica solo al documento y puede guardarse de forma permanente en **Ajustes → Usuarios**). El aviso no bloquea: también puedes pulsar **Continuar sin completar**, dejando constancia en pantalla de que el documento llevará huecos (`————`). Solo al continuar se generan el enlace y el código QR de firma.

Las plantillas se crean y editan en **Configuración → Clínico → Plantillas de consentimiento** (ver [Plantillas de consentimiento](./settings_consent-templates.md)); la ficha del paciente enlaza allí a quienes pueden escribir documentos. Abre el enlace en la tablet sin iniciar sesión del personal; caduca a los 30 minutos y admite una firma. El paciente o su representante indica su nombre, relación y documento de identidad (obligatorio para tutor o representante) y dibuja su firma. El PDF del consentimiento incluye el logotipo del membrete (o el nombre de la clínica), un único título, la franja de datos con paciente y facultativo, el texto corrido, el bloque de firmas y paginación en todas las páginas. Descarga el PDF firmado desde la ficha (los consentimientos ya firmados nunca se regeneran ni cambian su huella). Para revocar, genera un enlace de revocación y recoge una nueva firma; el consentimiento original se conserva. Las correcciones requieren un nuevo consentimiento.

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
