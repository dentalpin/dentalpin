---
module: documents
---

# documents — overview

Generates prescriptions, medical certificates, referral letters and
radiology requests as branded PDFs with configurable clinic letterhead
(name, logo, address, registration number).

## What it is

Standard clinic-scoped CRUD over a flat `GeneratedDocument` list:
create, list (filterable by patient, document type and status,
paginated), get, update (partial via `exclude_unset`), delete
(soft-delete / archive). A `POST /documents/generate` endpoint
renders the document as a branded PDF and publishes
`DOCUMENT_GENERATED` on the event bus (consumed by
`activity_journal`), and `GET /documents/{id}/download` streams the
rendered file.

Clinic letterhead overrides are configurable per clinic via
`GET/PUT /documents/settings/letterhead` (stored namespaced under
`clinic.settings["documents"]["letterhead"]`).

Cross-module reads: `patients` (for the patient demographics block in
the PDF). No cross-module writes. Prescription medication lines are
free text entered in the form — there is no catalog coupling. A
medication's optional `notes` (set through the API or the copilot) prints
on the PDF as a line under the drug name.

## Document types

| Type | Key content fields |
|---|---|
| `prescription` | diagnosis, medications (name/dose/frequency/duration/notes), notes |
| `medical_certificate` | diagnosis, description, recommendations, valid_from, valid_until |
| `referral` | referred_to, specialty, reason, clinical_summary, notes |
| `radiology_request` | exam_type, region, clinical_question, notes |

Content is stored as JSONB — each document type has a Pydantic schema
that validates the structure, but the column itself is schemaless for
forward compatibility. The schema is applied on create
(`POST /documents`, the `generate_document` tool) and on edit
(`PATCH /documents/{id}` replaces `content` as a whole); content that
does not fit is a 422.

## Integrity guarantees

- Documents are scoped per clinic (every query filters by `clinic_id`).
- Soft-delete via `status` column (`draft` → `generated` → `archived`).
- No hard deletes — document history is preserved.

## PDF generation

The generate endpoint:
1. Fetches the document + clinic + patient.
2. Resolves the letterhead from `clinic.settings["documents"]["letterhead"]`,
   falling back per-key to the clinic's native profile (name, address,
   phone, email, tax_id).
3. Renders an HTML template (`pdf.py`) with the document content,
   patient demographics (name, birth date, identity document when
   set — never the internal UUID) and clinic branding — `body`-only if
   WeasyPrint is unavailable it falls back to raw HTML.
4. Renders via WeasyPrint off the event loop (`asyncio.to_thread`,
   same pattern as billing).
5. Persists the file at `storage/documents/{clinic_id}/{document_id}.pdf`
   and stores the relative `file_path` on the row — only after the
   render succeeds does the status flip to `generated`, so no event
   fires for a document without a real file behind it.
6. Publishes `DOCUMENT_GENERATED`.

`GET /documents/{id}/download` streams the persisted bytes back as an
`application/pdf` attachment (404 if the document was never generated
or the file is missing; documents the download doesn't re-render).

## Data model

- `generated_documents` — `id`, `clinic_id`, `patient_id`,
  `document_type`, `title`, `status`, `content` (JSONB), `file_path`
  (nullable), `created_by` (nullable FK to `users.id`),
  `professional_id` (nullable FK to `users.id`, indexed, migration `doc_0005` — required for new informed consents), timestamps.

## Lifecycle

`installable=True`, `auto_install=False` (ships inactive, the admin
activates it from the module admin UI), `removable=True`. Own Alembic
branch (`documents`), rooted independently on core `"0001"`. The
initial migration FKs to `patients.id`; because `patients` has no
branch label of its own, `doc_0001` declares
`depends_on = ("pat_0003",)` (same pattern as
`patient_relationships.prel_0001`) so a fresh install orders the
patients chain first.

## Informed consents

Migration `doc_0006` adds `consent_templates.purpose`, the `consent_template_treatments` link table (template ↔ catalog item) and `generated_documents.template_id`/`purpose` (`depends_on = ("cat_0001",)`). The «Consentimientos» inbox (`consent_inbox.py`) derives the four lists from appointments, links and evidence; see the module `CLAUDE.md`.

Consent templates are scoped to the clinic and copied into each consent.
Templates carry `is_active` (migration `doc_0003`): `POST
/consent-templates/{id}/archive` and `/unarchive` (idempotent, `documents.write`)
toggle it, `GET /consent-templates` returns active templates unless
`?include_archived=true`, and creating a consent from an archived template is
refused with `409`. Consents already created from a template are unaffected
(they hold their own text snapshot) and stay readable, signable and revocable.
The signer also supplies an ID document (`consent_evidence.signer_id_document`, migration `doc_0004`): required when the relationship is `guardian` or `representative`, optional for the patient, normalised by NFKC folding, removing whitespace and format (Cf) characters, mapping dashes (Pd) to `-` and decimal digits of any script to `0-9`, and uppercasing, and limited to ASCII letters, digits and `-./` (max 32 after normalisation; the request schema allows 64 raw characters); a violation is a `422` before the link is consumed. Revocation signatures follow the same rule. It is printed in the signed PDF and returned by the staff evidence list.

Templates may contain `{{ variable }}` placeholders (`patient_name`, `patient_id_document`, `patient_birth_date`, `patient_phone`, `clinic_name`, `professional_name`, `professional_license`, `date`). `POST /consents` requires an active clinic practitioner (`professional_id`, `is_professional=true`; 422 otherwise) so `professional_name` / `professional_license` always reflect the chosen practitioner while `created_by` records the staff preparer. It fills placeholders once into the snapshot (allowlist regex, values escaped for Markdown, missing value → `————`), computes `missing_variables` via the pure `consent_readiness(...)` helper only for variables referenced in the template, and returns unknown names in `unknown_variables`. Staff can complete missing fields before generating a signing link via `POST /consents/{document_id}/complete` (with `overrides`, optional `patients.write`-gated `save_to_patient`, and automatic invalidation of pending links); see the module `CLAUDE.md`.

Informed consent PDFs use a dedicated renderer (`consent_pdf.py`, delegated from `DocumentPDFService._generate_html` only for `informed_consent`), featuring the clinic letterhead logo (or clinic name), a single title, patient/practitioner metadata strip, flowing Markdown body, unbroken patient+practitioner signature block, draft badge on unsigned previews, and `@page` footer with page numbers across all `PDF_LOCALES`. Prescriptions, certificates, referrals, radiology requests and already-signed consent PDFs are unchanged.

Each link stores its selected locale (default: clinic language); signed PDFs
localize the relationship and show signing time in the clinic timezone, in
the link locale's date order (`format_pdf_datetime`, #1743). The
QR is generated by the backend using the first configured `ALLOWED_ORIGINS`
entry and carries the token in the URL fragment; the same URL can be copied.
Staff create a 30-minute, single-use signing or revocation link. The public
endpoint only exposes that document. The link keeps its token in the URL
fragment, and the client sends it in the Authorization header rather than
the request path. Signing serializes on the document
row, stores independent evidence and writes the signed PDF once; SHA-256
is computed over those exact bytes. Downloads serve that file. Revocation
creates separate evidence and a PDF; the original is unchanged. Unsigned
consents may be edited, archived or rendered as previews. Editing or
archiving invalidates pending links under the document lock. The patient
card reads the evidence-backed signature state in one clinic-scoped query; archived
consents cannot receive new signing links. Regeneration does not unarchive
a consent. Signed consents cannot be
edited, archived or regenerated.

### Deleting an unsigned draft

`DELETE /documents/consents/{document_id}` requires `documents.write`.
Pending means a draft has a signing link. The patient card checks the
`deletable` flag from `GET /consents/signature-status` and the permission.
Under the same row lock as signing, the service verifies draft status,
absence of evidence and absence of a PDF. Editing a preview clears
`file_path` but leaves its file, so the check includes that path on disk.

The operation marks all unused links as used and sets the internal status
to `deleted`. Archive remains visible. Deleted rows disappear from lists,
counts and individual lookups, and cannot be restored via PATCH.
The snapshot retains `deleted_by` and `deleted_at` even without the optional
activity journal. When enabled, it records `document.consent_deleted` in
the same transaction. The existing status and JSONB columns suffice.

### Consent body formatting (#1171)

The snapshot on the consent (`content["text"]`) is the **source text** and
stays exactly what the template held. Markup is derived, never stored:
`consent_markdown.render_consent_body()` is the single function that turns
that text into HTML, and it is called by both consumers:

- `ConsentService.public_consent` returns it as `body_html` next to `text`.
  The signing page renders `body_html` with `v-html` and never `text`.
- `DocumentPDFService._render_body` embeds the same string in the consent
  PDF, so the page and the signed document cannot drift.

Supported subset: paragraphs, single newlines as `<br>`, `#`/`##`/`###` as
`h2`/`h3`/`h4` (deeper levels clamp to `h4`), `**bold**`, `*italic*`,
bullet (`-`, `*`) and numbered lists, backslash escapes. The renderer
enables only those markdown-it-py rules and emits a fixed tag allowlist
(`p br strong em h2 h3 h4 ul ol li`); the only attribute is
`value="<digits>"` on `li` inside `ol`, carrying the number the author typed
(browsers honour it; WeasyPrint does not, so `pdf.py` injects
`list_value_css()` `counter-set` rules). Runs of spaces and indentation
collapse (the old `white-space: pre-wrap` is gone). If the parser would drop
text (lists nested about 10 levels deep), the whole body is rendered as
escaped plain text with `<br>` instead; HTML, links,
images, code, quotes, rules, tables and entities are not parsed and remain
literal, escaped text.

Evidence: the signed PDF is written once and stored verbatim with its
SHA-256, so evidence never depends on this function. Changing the renderer
later only affects links not yet signed and previews, never an existing
signed or revocation PDF. A not-yet-signed consent is rendered from its
current text, so the page shows the same HTML a signature would print.

Staff evidence views and signed or revocation PDF downloads use the core
`RecordPatientAccess` dependency from #903. The public bearer-link flow has
no staff user; signing evidence records the signer, date, IP and user agent.
