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

# New consent

Three-step wizard, steps always visible at the top.

1. **What and who**: patient, template (the appointment's treatment suggests one) and practitioner (taken from the appointment when there is one, with its origin shown).
2. **Review**: the text with blanks highlighted and a list of data with ✓ (ready) or ! (missing). Typing a value and leaving the field saves it and the mark updates on its own. «Tooth/teeth to treat» is optional and not saved to the patient file. «Continue without completing» is allowed.
3. **Signature**: «On the tablet» (opens the signing page on this device), «With QR or link» or «On paper» (coming soon, disabled).
