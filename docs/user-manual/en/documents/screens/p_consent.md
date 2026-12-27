---
module: documents
screen: p_consent
route: /p/consent
last_verified_commit: 5aa0effc
related_endpoints:
  - GET /api/v1/documents/public/consents/current
  - POST /api/v1/documents/public/consents/current/sign
related_paths:
  - backend/app/modules/documents/frontend/pages/p/consent/index.vue
---

# Tablet consent signature

Open the link supplied by the clinic on the tablet without a staff session. The header displays the clinic, document title, patient (along with their identity document and date of birth when recorded on file) and assigned practitioner. Read the text, select patient, guardian or representative, and check or enter your name. When signing as the patient, the ID document field (national ID card or passport number) is prefilled from the patient record when a valid value is on file; you can edit it before signing and it remains optional. Switching to guardian or representative clears the field, where entering the signer's own ID document is required. Use ASCII letters (A-Z), digits and the characters `-`, `.` or `/`, spaces are ignored and digits typed on any keyboard are accepted. Draw the signature and confirm. The link expires after 30 minutes and accepts one signature. Revocation uses a separate link and signature.

Staff can display a QR code or copy the link to open it on the tablet. An administrator must configure the public application URL as the first entry in `ALLOWED_ORIGINS`. Unsigned previews are marked DRAFT; signed revocations are shown as revoked.

The consent text can include headings, bold, italic and lists. It is displayed already formatted and printed the same way in the signed PDF.
