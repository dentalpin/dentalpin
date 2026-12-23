---
module: documents
screen: consents_index
route: /consents
last_verified_commit: 5f72f42
related_endpoints:
  - GET /api/v1/documents/consents/inbox
  - GET /api/v1/documents/consents/inbox/summary
  - GET /api/v1/documents/consents/{id}/preview
  - DELETE /api/v1/documents/consents/{document_id}
  - POST /api/v1/documents/consents/{id}/links
related_paths:
  - backend/app/modules/documents/frontend/pages/consents/index.vue
---

# Consentimientos

Menú «Consentimientos». Reúne en un solo sitio lo que hay que hacer firmar y lo ya firmado, en cuatro pestañas con su contador:

- **Faltan**: citas de hoy a 7 días (se puede cambiar el periodo) cuyo tratamiento tiene un consentimiento enlazado y aún sin firmar. Un menor lleva la marca «menor». Con «Preparar» se abre el asistente ya relleno.
- **Pendientes**: consentimientos creados y sin firmar. Se puede reenviar el enlace (QR o enlace) o eliminar.
- **Firmados** y **Revocados**: por defecto los últimos 30 días; se abre el PDF firmado. Un consentimiento firmado o revocado no se puede eliminar.

Se filtra por paciente, profesional y fechas. Un consentimiento sin firmar (borrador, vista previa o archivado) se puede eliminar; si tenía un enlace pendiente, deja de funcionar.
