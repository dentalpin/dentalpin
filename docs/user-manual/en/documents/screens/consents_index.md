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

# Consents

«Consentimientos» menu. One place for what still needs signing and what is already signed, in four tabs with counters:

- **Missing**: appointments from today to 7 days ahead (the period can be changed) whose treatment has a linked consent that is not yet signed. Minors carry a «minor» mark. «Prepare» opens the wizard already filled in.
- **Pending**: consents created but not signed. The link can be resent (QR or link) or the consent deleted.
- **Signed** and **Revoked**: the last 30 days by default; the signed PDF opens from the row. A signed or revoked consent cannot be deleted.

Filter by patient, professional and dates. An unsigned consent (draft, preview or archived) can be deleted; a pending link stops working.
