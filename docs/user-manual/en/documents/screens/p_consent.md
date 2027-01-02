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

Open the link supplied by the clinic on the tablet without a staff session. The page uses the same design as the signed PDF: the letterhead logo (or the clinic name), the title, a strip with the patient and the practitioner (with their licence number), then the text, the signer's details and the signature box. It adapts to phones and tablets. The strip includes the patient's ID document and date of birth, as in the PDF, and only while the link is valid and unused. When the patient signs, the ID on file is already typed into the ID document field; choosing guardian or representative empties it and they must type their own. Read the text, select patient, guardian or representative, and enter your name. Enter your ID document (national ID card or passport number): it is required when you sign as a guardian or representative and optional when you are the patient. Use ASCII letters (A-Z), digits and the characters `-`, `.` or `/`, spaces are ignored and digits typed on any keyboard are accepted. Draw the signature and confirm. The link expires after 30 minutes and accepts one signature. Revocation uses a separate link and signature.

Staff can display a QR code or copy the link to open it on the tablet. An administrator must configure the public application URL as the first entry in `ALLOWED_ORIGINS`. Unsigned previews are marked DRAFT; signed revocations are shown as revoked.

The consent text can include headings, bold, italic and lists. It is displayed already formatted and printed the same way in the signed PDF.
