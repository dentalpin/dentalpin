---
module: documents
screen: consents_new
route: /consents/new
last_verified_commit: 5f72f42
related_endpoints:
  - POST /api/v1/documents/consents
  - POST /api/v1/documents/consents/{document_id}/complete
  - GET /api/v1/documents/consents/{id}/preview
  - POST /api/v1/documents/consents/{id}/links
  - DELETE /api/v1/documents/consents/{document_id}
related_paths:
  - backend/app/modules/documents/frontend/pages/consents/new.vue
---

# Nuevo consentimiento

Asistente de tres pasos, con los pasos siempre visibles arriba.

1. **Qué y quién**: paciente, plantilla (se sugiere la del tratamiento de la cita) y facultativo (viene de la cita si la hay; se indica de dónde sale).
2. **Revisar**: se ve el texto con los huecos resaltados y una lista de datos con ✓ (listo) o ! (falta). Al escribir un dato y salir del campo se guarda y la marca cambia sola. «Pieza(s) a tratar» es opcional y no se guarda en la ficha. Se puede «Continuar sin completar».
3. **Firma**: «En la tablet» (abre la firma en este equipo), «Con QR o enlace» o «En papel» (próximamente, desactivado).
