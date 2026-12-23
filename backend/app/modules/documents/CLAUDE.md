# Documents module

Generates prescriptions, medical certificates, referral letters and
radiology requests as branded PDFs with configurable clinic letterhead
(name, logo, address, registration number). Depends on `patients` for
the patient demographics block.

## Public API

Routes mounted at `/api/v1/documents/`.

- `GET    /documents`                — list, filterable by patient/type/status, paginated; `documents.read`
- `GET    /documents/{id}`           — single document; `documents.read`
- `POST   /documents`                — create (draft); `documents.write`
- `PATCH  /documents/{id}`           — edit title/content/status; `documents.write`
- `DELETE /documents/{id}`           — soft-delete (archive); `documents.write`
- `POST   /documents/generate`       — render document as branded PDF (WeasyPrint), persist under storage, flip to `generated`, publish `document.generated`; `documents.write`
- `GET    /documents/{id}/download`  — stream the generated PDF; 404 if never generated / file missing; `documents.read`
- `GET/PUT /documents/settings/letterhead` — letterhead overrides stored namespaced under `clinic.settings["documents"]["letterhead"]`; gated by core `admin.clinic.read`/`admin.clinic.write`; unset keys fall back to the clinic profile

## Informed consents

- `POST /documents/consents` — create an unsigned consent draft (`documents.write`). Requires an explicit active clinic practitioner (`professional_id`, membership `is_professional=true`; 422 otherwise, never accepting non-professionals even when they are the caller). Keeps the staff preparer in `created_by` and stores the practitioner in `generated_documents.professional_id` (migration `doc_0005`, nullable FK to `users.id`, indexed, reversible). Accepts optional `overrides` (`patient_id_document`, `patient_birth_date`, `patient_phone`, `professional_license`) and `save_to_patient` (requires `patients.write`; 403 otherwise; never writes `professional_license` to `User`). Returns `missing_variables` computed by the pure `consent_readiness(...)` helper only for variables the template actually references, plus `unknown_variables` when present.
- `POST /documents/consents/{document_id}/complete` — re-render an unsigned consent draft from its source template with completed `overrides` (`documents.write`, optional `patients.write` when `save_to_patient=true`), applying the same `consent_variables` Markdown escaping, clearing any preview PDF and invalidating all pending signing links under the document lock (409 if signed or archived).
- `DELETE /documents/consents/{document_id}` — soft-delete an unsigned draft,
  including one awaiting signature (`documents.write`, like creation). Returns
  204, 404 for missing/deleted/foreign or non-consent documents, 403 without
  permission, or 409 for a non-draft, a PDF or any signature/revocation evidence.
  Rechecks eligibility under the signing lock, invalidates outstanding links
  and records the actor and UTC time. Internal `deleted` rows are excluded
  from document and consent lookups. Generic document DELETE still archives.

Clinic-owned templates are snapshotted into consent documents. Templates can
be archived (`is_active=false`, `POST /consent-templates/{id}/archive|unarchive`,
`documents.write`): the list hides them unless `?include_archived=true`, and
`create_consent` raises `ConsentConflictError` (409) for an archived template.
Existing consents are unaffected. Staff can
issue a 30-minute bearer link for signing or revocation. Link tokens are
stored as hashes and the document row is locked before consuming a link.
The token lives in the URL fragment and is sent to the API in the
Authorization header, keeping it out of request paths and access logs.
The original signature publishes the existing transactional `document.generated`
event; revocation does not publish a second generation event.
Unsigned consents may be edited, archived and rendered as previews; edits and
archiving invalidate all pending links under the same document lock. Archived
consents cannot receive new signing links. A signed consent cannot be edited,
archived or regenerated; its persisted
PDF is downloaded verbatim. Revocations have separate signatures, dates,
PDFs and SHA-256 hashes, without rewriting the original. The public page
uses no staff session and mirrors the PDF design (logo, title, patient/practitioner strip with licence); its payload adds `professional_license`, `clinic_logo`, `patient_id_document`, `patient_birth_date` and `patient_national_id` (the clinic decided the strip may show them, as the PDF does) only while the link is valid and unused: an expired or used link is a 404 and reveals nothing. The page proposes `patient_national_id` as the signer's ID only when the signer is the patient. Evidence includes signer relationship, IP and user
agent. The migration is on the documents branch and is reversible.

The clinic-scoped `GET /consents/signature-status?patient_id=…` returns
signature and revocation evidence state plus a `deletable` flag for the
patient card and records a staff view. The flag describes document eligibility,
and the card also checks write permission.
The signing link stores its PDF locale, defaulting to the clinic language;
rendered signature times use the clinic timezone and localized relationship.
`ConsentService` owns consent operations and raises domain errors; HTTP routes
translate those errors. The backend renders the handoff QR using the first configured `ALLOWED_ORIGINS`
entry; it returns the matching fragment URL and PNG data URL to staff.

### Consent body formatting (#1171)

`consent_markdown.render_consent_body(text)` is the **only** place a consent
body becomes HTML (markdown-it-py with a rule allowlist plus our own token
walker emitting `p br strong em h2 h3 h4 ul ol li`; the only attribute is `value="<digits>"` on `li` inside `ol`, so typed numbers survive). The
snapshot `content["text"]` stays source text; `public_consent` returns
`body_html` and `pdf.py` embeds the same output, so the page and the signed
PDF cannot drift. The page renders `body_html` only, never `text`. Signed
PDFs are stored verbatim with their SHA-256, so changing the renderer cannot
alter signed evidence. Never hand-render a consent body elsewhere and never
add tags, attributes, links or images to the allowlist without a security
review. Single newlines render as `<br>` so pre-Markdown bodies look as before.
`white-space: pre-wrap` is gone: runs of spaces and indentation collapse.
WeasyPrint ignores `<li value>`, so `pdf.py` adds `list_value_css()` rules
(`counter-set`). If lists nest so deep that markdown-it drops text
(maxNesting), the renderer falls back to escaped plain text with `<br>`.

### Template variables (#1171)

`consent_variables.fill_template_variables` fills `{{ name }}` placeholders
**once, at snapshot time** in `ConsentService.create_consent`; the template
keeps the raw text and existing or signed consents are never rewritten. It
is a regex (`\{\{\s*([a-z_]+)\s*\}\}`) over the `VARIABLE_NAMES`
allowlist, not Jinja: no filters, expressions or attribute access, and
inserted values are not re-scanned. Names, from existing model fields only:

| Variable | Source |
|---|---|
| `patient_name` | `patient.first_name last_name` |
| `patient_id_document` | `patient.national_id` |
| `patient_birth_date` | `patient.date_of_birth`, `format_pdf_date` |
| `patient_phone` | `patient.phone` (only inserted when explicitly present in the template) |
| `clinic_name` | `DocumentPDFService._letterhead(clinic)["name"]` (same as the PDF header) |
| `professional_name` | selected practitioner's first and last name (`generated_documents.professional_id`) |
| `professional_license` | selected practitioner's `user.professional_id` (or per-document override) |
| `date` | The day the consent is prepared (created): `clinic_today(clinic.timezone)`, `format_pdf_date`; the signing time is printed separately in the signed PDF |

The date locale is the clinic `communication_language` (as for signing
links; `en` if it is not a PDF locale). A missing or blank value becomes a
visible blank of four em dashes (`————`, `BLANK`) so staff notice it and
type it while the consent is still editable. Em dashes are not Markdown syntax:
unlike `____` (an underscore run that can pair with another blank into emphasis
and vanish) it needs no escaping, so the edit box shows exactly what is printed. An unknown (or upper-case) name stays verbatim and is returned once
in `data.unknown_variables` of `POST /consents` (omitted when empty); the
create never fails because of it. Values are one line of plain text:
whitespace is collapsed and the characters backslash, `*`, `_` and backtick are backslash-escaped, plus a leading
`#`, `-`, `+` or `1.`/`1)` when the placeholder sits at a block start (start of
the line, or after only list/heading markers such as `- `, `1. `, `## `), and an
all-digit value followed by `.` or `)` in the template ends with a backslash so
that character is escaped, so `*Ana*` or `1. Foo` cannot become formatting in
`render_consent_body`. Adding a variable: extend `VARIABLE_NAMES` and
`build_values`, the frontend list in `DocumentsConsentTemplatesPage.vue`, the
`variablesHelp` strings and the user manual.

## Dependencies

`manifest.depends = ["patients", "agenda", "catalog"]` — patient demographics
for the PDF body; `agenda` and `catalog` for the consents inbox (`consent_inbox.py`,
the only file that reads appointments; it also reads `appointment_treatments`, owned by
`treatment_plan`, as a bare `sa.table(...)` with no import or FK). The `doc_0001` migration FKs to `patients.id` (declared
`depends_on = ("pat_0003",)` — patients has no branch label) and
`users.id` (core). Prescription medication lines are free text; there
is no catalog coupling. A medication's optional `notes` prints on the PDF
as a smaller line under the drug name, HTML-escaped like every other
value (#1425); the staff form has no input for it, the API and the
copilot's `generate_document` tool set it.

## Tenancy

`GeneratedDocument` has its own `clinic_id` column and every lookup
filters on it. `create_document` verifies the patient belongs to the
calling clinic (`PatientService.get_patient`) and returns `None`
otherwise — the router surfaces a 400, so a document can never
reference an out-of-clinic patient.

## PDF rendering (`pdf.py` and `consent_pdf.py`)

- WeasyPrint via `asyncio.to_thread` (mirrors billing). `pdf.py` renders prescriptions, medical certificates, referrals and radiology requests unchanged; for `informed_consent`, `DocumentPDFService._generate_html` delegates to `consent_pdf.render_consent_html` (dedicated layout with letterhead logo or clinic name, single coral-underlined title, patient/practitioner metadata strip without UUID, flowing Markdown body, unbroken patient+practitioner signature block, visible draft badge on unsigned previews, and `@page` footer with clinic details + localized page counter — no "Generated with DentalPin"). Legacy drafts without `professional_id` omit the practitioner cell and signature line. Signed consent PDFs are stored verbatim on disk and served with SHA-256 verification without ever regenerating them.
- All 15 `PDF_LOCALES` are covered in both `pdf._LABELS` and `consent_pdf.CONSENT_PDF_LABELS` (guarded by `tests/test_pdf_label_coverage.py`).
- `ConsentCard.vue` reuses `ConsentProfessionalSelect.vue` + `useConsentProfessionalDefault.ts` (resolving defaults in order: today's non-cancelled appointment → active treatment plan → current user if practitioner → empty, querying optional `agenda`/`treatment_plan` endpoints only when active without expanding `manifest.depends`) and `ConsentReadinessPanel.vue` ("Before signing" step before generating the signing link/QR).
- Letterhead resolves `clinic.settings["documents"]["letterhead"]`
  first, falling back per-key to the clinic profile (name, address,
  phone, email, tax_id). `logo` is an inline data URL when set.
- `generate_pdf` renders **before** flipping status, so a broken
  document never publishes an event. The bytes are written to
  `storage/documents/{clinic_id}/{id}.pdf`; `file_path` is the
  relative path. `download_pdf` reads that file back (409/404 if not
  generated yet).
- Alias `pdf.py:DocumentPDFService` — never hand-render HTML elsewhere.
- **Every host locale renders** (#524). `_LABELS` carries all ten in
  `PDF_LOCALES`, the endpoint validates with `PDF_LOCALE_PATTERN`, and
  the page and the patient-card consent preview (#1041) pass the UI locale. Arabic sets `dir="rtl"` on `<html>`,
  as billing's invoice does. Adding a locale to `PDF_LOCALES` without a
  label set here fails `tests/test_pdf_label_coverage.py`, which
  discovers every module shipping a `pdf.py`. Clinical text the user
  typed is reproduced verbatim — only the captions are localized.
  Printed dates go through `app.core.pdf_locales.format_pdf_date` /
  `format_pdf_datetime` (#1180), shared with every other PDF, so a
  Hungarian page reads `2026. 11. 26.`; never hard-code `%d/%m/%Y`. The
  consent signature line too (#1743): `sign_consent` formats `signed_at` with
  `format_pdf_datetime` in the link locale plus the zone abbreviation.
- A medical certificate prints `valid_from` / `valid_until` (#1411) as
  "Valid from" / "Valid until" blocks, each only when set. Rows saved before `PATCH`
  validated content (#1410) may hold a non-ISO value; `_pdf_date_text`
  prints it verbatim (escaped) instead of failing.
- The patient block prints the identity document (#1650) as
  `<NATIONAL_ID_TYPE upper> <national_id>` (`_patient_id_document`)
  under the localized `doc` label, escaped, and drops the row when
  `national_id` is empty. Never the patient UUID.

## Events

### Published

| Event | Payload | When |
| --- | --- | --- |
| `document.consent_deleted` | `{clinic_id, document_id, patient_id, actor_id, occurred_at}` | `ConsentService.delete_consent` after invalidating links (transactional, `db=db`). `activity_journal` records the staff actor and UTC timestamp. |
| `document.generated` | `{document_id, clinic_id, patient_id, document_type, title, generated_by?, authored_by?}` | After successful PDF render **and** file write (transactional, `db=db`) |

`activity_journal` picks up `document.generated` for timeline entries and
attributes it to `generated_by` (the user who rendered it). The author is
`authored_by`, never `created_by`: the journal reads `created_by` as the
actor. A public consent signature has no `generated_by`, so the row has
no actor (#1409).

### Consumed

None — the module does not subscribe to any events.

## Permissions

Module permissions: `documents.read`, `documents.write`. Default role
grants (from `manifest.role_permissions`):

- **admin**: full management.
- **dentist**: read + write — prescribers generate documents.
- **assistant**: read-only — can view but not create.

Letterhead settings reuse the core `admin.clinic.read`/`admin.clinic.write`
permissions (clinic-profile concern), not a module permission.

## Tools exposed

| Tool | Category | Wraps | Permission |
|---|---|---|---|
| `generate_document` | WRITE | `DocumentService.create_document` + `DocumentService.generate_pdf` | `documents.write` |

`document_type` is a `Literal` constrained to the four supported
types; `created_by` is attributed via `ctx.supervisor_id` (the human
in the loop, same convention as `agenda`/`payments`). The handler
builds `DocumentCreate`, so `content` is validated against
`CONTENT_SCHEMAS` and dates are normalised exactly as on
`POST /documents`; a payload that does not fit returns
`{"error": "invalid", "detail": ...}` and nothing is stored (#1182).
The tool has no UI locale, so the PDF renders in the clinic's
`communication_language` (`es` when unset, `en` when it is not a PDF
locale), resolved like the consent signing link, not the service's `es`
default (#1747).
`title` is capped at 200 in the arg schema. Returns
structured metadata only — no free prose — so it stays cloud-eligible
(no `exposes_free_text`).

## Lifecycle

- `installable=True`, `auto_install=False` (ships inactive, the admin
  activates from the module admin UI), `removable=True`.
- Own Alembic branch (`documents`), rooted independently on core
  `"0001"` with `depends_on = ("pat_0003",)` — fresh installs order
  the patients chain before this module's patients FK.
- Uninstall round-trip test in `test_uninstall_roundtrip.py`.

## Frontend

Nuxt layer at `frontend/` with:
- Page: `/documents` — document list with type/status/patient filters
  and a download action on generated rows.
- Modal: document creation with a server-search patient picker
  (UInputMenu pattern), client-side required-field gating, form inside
  the `#body` slot.
- Settings: letterhead editor card registered via
  `registerSettingsPage` (category `billing`).
- Navigation: sidebar entry gated on `documents.read`, order 75, and
  «Consentimientos» (`/consents`, order 74).
- Pages `/consents` (inbox: Faltan / Pendientes / Firmados / Revocados, filters, resend,
  delete unsigned, view signed PDF) and `/consents/new` (3-step wizard: patient+template+
  practitioner, fill blanks with live ✓/! rows, sign on tablet / QR or link; «En papel»
  is a disabled placeholder reserved for CK). The template editor sets `purpose` and the
  linked treatments.

### Consents inbox (CG2)
- «Faltan» = non-cancelled appointments (default today..+7 d, clinic timezone) whose
  treatment matches a catalog item linked to an active `treatment` template with no
  consent signed for that appointment/template pair. Treatment comes from
  `appointment_treatments.catalog_item_id` and, as fallback, from the legacy free-text
  `Appointment.treatment_type` matched by normalised name/code.
- Signed/revoked default to the last 30 days (evidence `signed_at`); pending = all.
- Unsigned consents (drafts, previews, archived) can be deleted; signed or revoked ones
  never (409). Deleting kills the pending link and removes the preview PDF.
- `{{ treatment_teeth }}` («Pieza(s) a tratar») is completable and non-blocking, free text,
  never saved to the patient.
- Endpoints: `GET /consents/inbox`, `/consents/inbox/summary`, `GET /consents/{id}/preview`,
  `GET|PUT /consent-templates/{id}/treatments` (`documents.read` / `documents.write`).
- Practitioner: only `treatment` templates name one (`professional_id` required there; 422 without it).
  WhatsApp, data-protection, commercial and review-reminder consents are the clinic's as data
  controller: no practitioner in the wizard, strip, signing page or the PDF's final block (the clinic
  is named there). The template editor warns when such a template uses `{{ professional_* }}`.
- Template order: `consent_templates.sort_order` (migration `doc_0006`), moved with
  `PUT /consent-templates/order` (full id list); new templates go last; lists and pickers keep it.
- The signed PDF's final block shows the practitioner as name + licence only (no empty signature line).
- No nav badge: the menu has no counter mechanism; counts live in the inbox tiles.

## Gotchas

- **The consent PDF prints `document.title`** (#1040): it is what the
  tablet showed, so it is part of the signed evidence.

- **The PDF footer lives in the `@page` bottom margin** (#1039): a fixed
  box inside the content area printed over the text of every full page.

- **PATCH validates content like POST (#1410).** `content` on
  `PATCH /documents/{id}` replaces the stored one, so
  `update_document` runs it through `schemas.normalize_content` (the
  helper `DocumentCreate` uses) for the document's type; a misfit is a
  422 and nothing is stored. The edit modal sends every type's keys;
  the others are dropped, as on create.
- **An edit drops the PDF (#1006).** Changing the title or content of any
  document clears `file_path` and returns a generated one to draft. A
  `PATCH status=generated` is a 422 unless it restores an unedited document
  that still has its file; only `/generate` creates one.
- **GDPR erasure retains generated documents.**
  `erasure.DocumentsErasureContributor` owns the `documents` coverage
  scope (ADR 0038, #657) and writes nothing: a prescription or
  certificate must match the copy handed to the patient or the pharmacy
  (Art. 17(3)(c)/(h)). `content` is a free-form JSONB snapshot, so all
  three erasure categories are declared. Consent evidence, including the
  signer's name and ID document, is retained because the signed PDF prints
  both and its SHA-256 is the legal proof. Because the module is
  `auto_install: False`, a clinic that never installed it gets no
  `documents` coverage row at all — the registry only collects from active
  modules.

## CHANGELOG

See `./CHANGELOG.md`.

Staff evidence views and signed or revocation PDF downloads use the core
`RecordPatientAccess` dependency from #903. The public bearer-link flow has
no staff user; signing evidence records the signer, date, IP and user agent.
