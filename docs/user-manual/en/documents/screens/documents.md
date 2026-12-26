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

# Documents

Found under the **Documents** sidebar entry (or from the patient file
tab). The list shows all generated documents for the clinic, ordered
by most recent.

## What you can do

- **Filter** by document type (prescription, certificate, referral,
  radiology request) or status (draft, generated, archived).
- **Create** a new document — pick the patient (with a live server
  search), type, title and fill in the type-specific content fields.
- **Edit** a document's title or content (drafts only).
- **Generate** — renders the document as a branded PDF with the
  clinic letterhead (name, logo, address, registration number). A
  generated document appears in the patient timeline. The PDF's field
  labels and its title (*Referral letter*, *Medical certificate*, …)
  follow the language you are using the app in — all ten of them, with
  Arabic and Persian laid out right-to-left. Clinical text you typed is reproduced
  as written; it is not translated. The patient block shows the
  patient's identity document (e.g. *DNI 12345678Z*) when one is saved
  in their file, and leaves the row out otherwise.
- **Download** — save the generated PDF from a `generated` row.
- **Archive** (soft-delete) — hides the document from the active list
  but preserves the record for history.

## Document types

| Type | Description |
|---|---|
| **Prescription** | Medications with dose, frequency and duration |
| **Medical certificate** | Diagnosis, description, recommendations and the validity period (*Valid from* / *Valid until*, both optional); the dates set are printed on the PDF in the PDF's language format |
| **Referral letter** | Referred-to professional, specialty and clinical summary |
| **Radiology request** | Exam type, region and clinical question |

## Clinic letterhead

Under **Settings → Billing → Document letterhead** the clinic can
override the branding used on generated PDFs: header name, address,
phone, email, registration/license number and a logo image. Fields
left blank fall back to the clinic profile.

## Who can use it

Admins and dentists can create and generate documents. Assistants
have read-only access. Other roles need to be granted
`documents.read` / `.write` explicitly from the module admin UI.
The letterhead editor requires `admin.clinic.write`.

## Informed consents

From the patient record, select a clinic template (archived templates are not offered) and the responsible **practitioner** (required; only active clinic practitioners appear). The selector defaults to the practitioner on today's appointment for the patient, otherwise the one assigned to the active treatment plan, or your own account if you are a practitioner, showing where the default came from and letting you change it before creating.

Clicking **Create consent** creates the draft and checks any variables the template uses (patient ID document, date of birth, phone, and practitioner licence number). If any are missing, the **Before signing** panel lets you complete them in place (optionally saving the patient fields to the patient record when you hold `patients.write`; a practitioner licence override applies only to this document and can be saved permanently under **Settings → Users**). The warning never blocks: you can also choose **Continue without completing**, which shows an on-screen notice that the document carries blanks (`————`). Only after continuing are the signing link and QR generated.

Templates are created and edited under **Settings → Clinical → Consent templates** (see [Consent templates](./settings_consent-templates.md)); the patient card links there for users who can write documents. Open the link on the tablet without a staff session; it expires after 30 minutes and accepts one signature. The patient or representative provides their name, relationship and ID document (mandatory for a guardian or representative) and draws their signature. The consent PDF renders with the clinic letterhead logo (or clinic name), a single title, a patient/practitioner data strip, flowing text, a patient and practitioner signature block, and page numbering on every page. Download the signed PDF from the record (already-signed PDFs are never regenerated and keep their stored SHA-256). To revoke, create a revocation link and collect a new signature; the original consent remains intact. Corrections require a new consent.

Before signing, the consent can be edited, archived or rendered as a preview. The preview is rendered in your interface language. Editing or archiving invalidates outstanding links; create a new link after editing.

### Delete a draft

If you chose the wrong template, find the draft in the patient record.
Select **Delete** next to **Archive**, check the title and confirm.
The consent disappears from the patient record and Documents. All signing
links stop working, even if someone already opened one. The action is
logged and cannot be undone from the patient record.

Deletion requires the same permission as creating a consent. Only drafts
without a signature, revocation or PDF offer this action, including those
awaiting signature. If you already generated a preview, you can archive
the unsigned consent to keep it visible.
