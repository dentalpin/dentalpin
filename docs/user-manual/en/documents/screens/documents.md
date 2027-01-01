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
| **Treatment need report** | Concise letter for the patient or another specialist with treatment, tooth, clinical reason, orthodontic context, practitioner license number, and mandatory review before generating the PDF |
| **Completed treatments summary** | Summary list of completed treatments (date, treatment, tooth) with practitioner signature and mandatory review |
| **Certificate of attendance** | Non-clinical attendance certificate issued by reception or staff for the patient or their companion (date and actual, scheduled, or date-only hours) |

In these three documents the **Letter text** field is filled with a proposed wording built from the data above; you can type over it freely. Once edited it no longer updates by itself, and **Restore suggested text** goes back to the automatic wording. The PDF prints exactly that text (a blank line separates paragraphs). Do not write diagnoses, treatments or health data in the attendance certificate.

## Clinic letterhead

Under **Settings → Billing → Document letterhead** the clinic can
override the branding used on generated PDFs: header name, address,
phone, email, registration/license number and a logo image. Fields
left blank fall back to the clinic profile.

## Who can use it

Admins and dentists can create and generate documents. Assistants
have read-only access to clinical documents plus `documents.attendance.write`
for attendance certificates. Receptionists have `documents.attendance.write`
to create, edit drafts, generate, and download attendance certificates only.
Custom roles can be granted these permissions from **Settings → Roles**.
The letterhead editor requires `admin.clinic.write`.

## Informed consents

From the patient record, select a clinic template (archived templates are not offered) and create the consent. Templates are created and edited under **Settings → Clinical → Consent templates** (see [Consent templates](./settings_consent-templates.md)); the patient card links there for users who can write documents. Open the link on the tablet without a staff session; it expires after 30 minutes and accepts one signature. The patient or representative provides their name, relationship and ID document (mandatory for a guardian or representative) and draws their signature. Download the signed PDF from the record. To revoke, create a revocation link and collect a new signature; the original consent remains intact. Corrections require a new consent.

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
