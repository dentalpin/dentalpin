# Changelog — documents module

- fix: Localize signed consents using the link locale and clinic time; show revoked state, backend-generated QR handoff, and unsigned draft labels. Move consent operations to a domain service.

## Unreleased

- fix(consents): `ConsentReadinessPanel` sends every typed override (so corrections after a field leaves `missingVariables` are persisted) and never writes to the patient record on `@blur` (persisting only on explicit Continue); anchor single-sided inbox period filters (`from` in the future or `to` in the past) on the given date instead of returning 422; include all consent purposes in the `pending` inbox tab; use `fold_contains` for accent-insensitive patient search; declare `treatment_plan` in `manifest.depends` and use `AppointmentTreatment`; audit `GET /consents/{id}/preview` via `record_access`; keep `.consent-page` readable in dark mode on a light paper surface.
- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- feat(consents): the practitioner is required only for `treatment` templates; other purposes carry none and the PDF names the clinic. Templates can be ordered (`sort_order` in `doc_0006`, `PUT /consent-templates/order`). The consent PDF no longer prints an empty practitioner signature line.
- feat(consents): «Consentimientos» section (`/consents`, `/consents/new`): inbox with Faltan / Pendientes / Firmados / Revocados, 3-step wizard with live data checks, template purpose and linked treatments, `{{ treatment_teeth }}`; `manifest.depends` += `agenda`, `catalog`.
- feat(consents): the public signing page shows the patient's ID document and date of birth in its strip (as the PDF does) and proposes the ID document when the patient signs; a guardian or representative types their own. The data is only in the response of a valid, unused link (expired or used links stay a 404).
- feat(consents): staff can delete any consent that was never signed or revoked — drafts, previews and archived ones — from the patient card; `DELETE /documents/consents/{id}` rejects (409) any consent with signature or revocation evidence and removes the unsigned preview PDF and pending links. New completable variable `{{ treatment_teeth }}` ("Pieza(s) a tratar"): counts as a missing datum in "Before signing" without blocking and is never saved to the patient. "Before signing" rows now show their ready/missing state and an "x of y ready" counter that follow the typing. Fix the mojibake in the template-variables help and the blanks warning (all locales).
- feat(consents): migration `doc_0006` — `consent_templates.purpose` (`treatment`, `data_protection`, `whatsapp`, `commercial`, `review_reminders`; default `treatment`, no behaviour change yet), table `consent_template_treatments` (templates linked to catalog treatments) and `generated_documents.template_id` / `purpose` (filled when a consent is created, backfilled from `content.template_id`). `documents` now depends on `agenda` and `catalog` for the consents inbox.
- feat(consents): the public signing page (`/p/consent`) takes the signed PDF's design: letterhead logo, kicker and title, patient/practitioner strip with the licence number, readable body and a separated signer/signature block, responsive from phones to tablets. `GET /public/consents/current` now also returns `professional_license` and `clinic_logo` (inline `data:image/` only); it still sends no ID document or birth date. Same text as the PDF (`body_html`).
- feat(consents): phase 1 — explicit practitioner (`professional_id` column on `generated_documents`, migration `doc_0005`, reversible), pre-signature missing-data readiness check (`consent_readiness`, `missing_variables`, `POST /documents/consents/{id}/complete` with optional `patients.write`-gated patient save and link invalidation), and dedicated informed-consent PDF renderer (`consent_pdf.py`) with letterhead logo, single title, patient/practitioner metadata strip, flowing body, unbroken patient+practitioner signature block, and `@page` pagination across all `PDF_LOCALES` (including RTL and CJK). Prescriptions, certificates, referrals, radiology requests and already-signed consent PDFs are unchanged.
- feat(#1871): the public signing page shows the patient's identity document and date of birth under their name, formatted like the signed PDF. When the patient signs, the signer ID field is prefilled with the ID on record (only if it passes the signer check); choosing guardian or representative clears it. The public payload gains `patient_id_document`, `patient_birth` and `signer_id_proposal`; nothing is exposed beyond what the PDF prints.
- fix(security): PDFs render through `app.core.pdf_render`, which only loads `data:` images.
- fix(#1743): the signed (and revoked) consent PDF prints the signature time in the link locale's date order through `format_pdf_datetime` (`2026. 12. 20. 04:26 EST` in Hungarian) instead of a fixed `dd/mm/yyyy`; es/en output is unchanged. Consents already signed keep their stored PDF.
- fix(#1747): a document the copilot's `generate_document` tool generates renders in the clinic's `communication_language` (`en` when it is not a PDF locale); it was always rendered in Spanish, the service default.
- fix(#1702): saving the document letterhead persists it. The PUT mutated the loaded `clinic.settings` dict in place and assigned the same object back, so no UPDATE was written and the settings page showed empty fields after a reload.
- fix(#1708): on Settings → Consent templates, "Edit template" scrolls the editor below the list into view and focuses the text; before, the click loaded the template off-screen and looked like it did nothing.
- fix(#1650): the PDF patient block (certificates, referrals, radiology requests, signed consents) prints the patient's identity document (`DNI 12345678Z`) under the localized "Document" label instead of the internal patient UUID under a hard-coded "ID"; the row is left out when the patient has no `national_id`.
- fix(#1559): the documents list goes back to page 1 when the type or status filter changes; it kept the current page, so filtering from page 3 showed an empty list with no pager to get back.
- feat(#1595): Staff with `documents.write` can confirm deletion of an unsigned consent draft without a PDF. This hides it, invalidates outstanding signing links and records the deletion.

- feat: support `{{ patient_phone }}` in consent templates using the patient phone, with a visible blank when absent. Existing consent snapshots are unchanged.

- feat(i18n): Chinese (zh-CN) clinical-document and consent PDF labels, with a CJK font fallback.

- fix(#1409): `document.generated` names the user who rendered the PDF `generated_by` and the document's author `authored_by` (was `created_by` = author), so activity_journal attributes a generation to whoever generated it, and a consent the patient signs on the public link has no staff actor instead of the preparer. `DocumentService.generate_pdf` takes `generated_by`.
- fix(#1410): `PATCH /documents/{id}` validates `content` against the document type's schema through the same `normalize_content` helper as `POST /documents` and the copilot tool; content `POST` would refuse (e.g. a medication given as a plain string) is a 422 and nothing is stored. Accepted content is normalised like on create (dates as ISO strings, other types' keys sent by the edit modal dropped), so saving the modal unchanged keeps the PDF.
- fix(#1411): a medical certificate's PDF prints its validity period (`valid_from` / `valid_until`, new "Valid from" / "Valid until" labels in every PDF locale, dates via `format_pdf_date`), and the create/edit modal has the two date fields (`documents.content.validFrom` / `validUntil` in all locales). The dates were stored but printed nowhere.
- fix(#1425): a prescription medication's `notes` ("take with food") prints on the PDF as a line under the drug name; it was stored but left off the paper.
- feat(#1329): Persian (`fa`) labels for the document and consent PDFs, printed right to left through the shared `RTL_LOCALES` list.

- feat(#1171): template variables for consents. `{{ patient_name }}`, `{{ patient_id_document }}`, `{{ patient_birth_date }}`, `{{ clinic_name }}`, `{{ professional_name }}`, `{{ professional_license }}` and `{{ date }}` in a consent template are filled once when a consent is created from it (plain regex over an allowlist, no template engine), so the professional sees the filled text, can edit it while unsigned, and the signed PDF matches. A missing value becomes a visible blank of four em dashes (`————`), which is not Markdown syntax, so it cannot pair into emphasis and reads naturally in the edit box; unknown names stay verbatim and are listed in `unknown_variables` of the `POST /consents` response (the card shows a warning). Values are inserted as plain text with Markdown characters escaped, and cannot open a list or heading even after a list/heading marker or before a `.`/`)` in the template. Templates, existing consents and signed evidence are unchanged; no migration. Help line in the template editor, translated in all locales.
- fix(#1171): the signer ID document is stored as ASCII. After NFKC (full-width `１２３` becomes `123`), whitespace and invisible format characters (zero-width space, soft hyphen) are removed, typographic dashes become `-` and decimal digits of any script (Arabic-Indic `١٢٣`, Persian, Devanagari...) become `0-9`; then only `A-Z`, `a-z`, `0-9`, `-`, `.` and `/` are accepted (previously any Unicode letter or digit was stored as typed, e.g. `Ñ` or Cyrillic look-alikes). The 32-character limit and the 422 error are unchanged. The signing page's ID input now carries `maxlength="64"`, matching the `signer_id_document` schema limit, and its hint lists the accepted characters in every locale.
- fix(#1232): cancelling an edit of a prescription's medications no longer changes the list; the modal edits a copy of the document content.
- fix(#1232): the create/edit document modal resets its form on every opening, so "New document" no longer comes back with the previous patient, title and content after a create or a cancelled draft, and a cancelled edit no longer reappears.
- fix(#1180): document PDF birth date and issue timestamp follow the PDF locale through the shared `app.core.pdf_locales` helpers; es/en keep dd/mm/yyyy.
- feat(#1171): consent texts accept a small Markdown subset (headings, **bold**, *italic*, bullet and numbered lists; single newlines stay line breaks). One backend renderer, `render_consent_body`, with an allowlist of tags feeds both the public signing page (`body_html` in `GET /public/consents/current`, rendered instead of the raw text) and the consent PDF. Stored snapshots and signed PDFs are unchanged. New dependency: `markdown-it-py`. Syntax help in the template editor, translated in all locales.
- feat(#1171): the signer's ID document. `POST /public/consents/current/sign` takes an optional `signer_id_document`; it is required (422 otherwise) when `relationship_to_patient` is `guardian` or `representative`, stripped and uppercased, at most 32 characters of letters, digits, `-`, `.` and `/`, with no country-specific checksum. It applies to signatures and revocations alike. Stored in the new nullable `consent_evidence.signer_id_document` column (migration `doc_0004`, reversible), printed next to the signer name in the signed PDF (new `consent_id_document` label in every PDF locale), returned by `GET /consents/{id}/evidence`, and retained on GDPR erasure like the signer name. The signing page gets the input and `documents.consent.idDocument` / `idDocumentHint` strings in every locale. Evidence and PDFs signed before the migration are unchanged.
- fix(#1182): the copilot's `generate_document` tool validates `content` per document type and caps `title` at 200 through `DocumentCreate`, like `POST /documents`; a bad payload returns an `invalid` tool error instead of creating a document.

- fix(#1042): a failed signature submit keeps the form and offers a retry; only 404 / 409 mean the link is spent.
- fix(#1040): the consent and revocation PDFs print the consent's title.
- fix(#1039): the PDF footer sits in the page's bottom margin; it printed over the text of every full page.
- fix(#1006): editing the title or content of any document drops its PDF (only consents did), and `status=generated` can't be set on a document without a matching file.
- fix(#1041): the patient-card consent preview passes the UI locale to `/documents/generate`, so captions and the DRAFT watermark are no longer always Spanish.

- i18n: translate the consent-template Settings strings (`documents.settings.cards.consentTemplates.*`, `documents.settings.consentTemplates.*`) in ar, de, fr, hi, hu, it, pl, pt, ta and te, and extend the consent translation guard test to cover them. Native review is advisable for ar, hi, ta, te, hu, pl.
- fix: the consent templates list in Settings uses the same subtle row separator as the other Settings cards instead of the default heavy border.
- i18n: translate the consent templates, signing page and `informed_consent` type strings in ar, de, fr, hi, hu, it, pl, pt, ta and te (they held the English text since #906); the consent PDF labels were already translated. Add a test that fails when a `documents.consent.*` value equals English in a non-en locale. Native review is advisable for ar, hi, ta, te, hu, pl.
- Audit authenticated document views and generated PDF downloads. (#903).
- Allow editing, archiving and preview generation before a consent is signed; edits and archival invalidate outstanding signing links. Signed consent evidence remains immutable.
- feat: consent template create/edit moves from the patient consent card to a new Settings → Clinical → Consent templates page, gated on `documents.write` (the permission the template endpoints already require). The card keeps the template select and links to the new page. No API changes.
- feat: archive and unarchive consent templates (`POST /documents/consent-templates/{id}/archive` and `/unarchive`, `documents.write`; new `consent_templates.is_active` column, migration `doc_0003`). `GET /documents/consent-templates` returns active templates by default and takes `include_archived=true`; creating a consent from an archived template is refused with 409. Consents already created from an archived template stay readable, signable and revocable. Settings → Consent templates lists archived templates (muted, "Archived" badge) with Archive/Restore actions; the patient card select only offers active ones. Translated in all locales.

- feat(#876): add clinic consent templates, one-use tablet signing and independently signed revocations; retain the exact signed PDFs and SHA-256 evidence, and record authenticated evidence views and downloads.

- fix(#828): "Download PDF" saved generated documents as `….pdf_` on Windows. The filename regex kept the closing quote of `filename="….pdf"`, and the browser replaced the `"` with `_`.

- Wrap patient metadata on generated PDFs so details stay within the page in LTR and RTL layouts.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix: date-only fields (`YYYY-MM-DD`) are parsed as local midnight
  (`parseDateOnly`, host `utils/wallClock.ts`) instead of `new Date(s)`, which
  is UTC midnight and rendered every such date one day early in zones behind
  UTC — all of the Americas.
- feat(#657): owns the `documents` GDPR erasure coverage scope
  (`get_erasure_contributors()`). Issued prescriptions, certificates and
  referrals are retained as clinical records (Art. 17(3)(c)/(h)). The
  module is `auto_install: False`, so a clinic that never installed it no
  longer sees a coverage claim for it at all — previously `gdpr`'s
  hardcoded `clinical` row covered these documents unconditionally.

- feat(i18n): Hindi (`hi`) locale for the module's frontend layer; Hindi document PDF labels.
- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- feat(i18n): Telugu (`te`) labels for the managed-document PDF.
- feat(#509): the managed-document PDF for `pt-BR` reuses the `pt` labels.

- fix(#524): the managed-document PDF renders in every host locale.
  `_LABELS` held only `es`/`en`, the endpoint's pattern was `^(es|en)$`
  and the frontend sent no `locale` at all — so every clinic, in every
  language, got Spanish referral letters and medical certificates with
  no way to change it. Eight label sets added (overlapping terms lifted
  verbatim from the prescriptions and billing sets so a clinic's
  paperwork reads consistently), `PDF_LOCALE_PATTERN` on the endpoint,
  `dir="rtl"` for Arabic as billing already does, and the page now
  passes the UI locale.

- Follow-up: drop dead `TEMPLATE_MAP` (service.py) / `_DOC_NAMES`
  (pdf.py); roundtrip test docstring states the real `depends_on`.
- feat(#232): sidebar entry grouped under the Clinical header (`nav.section` "clinical").
- feat(i18n): Arabic (`ar`) locale for the module's frontend layer.
- feat(#228): Initial documents module — prescriptions, medical
  certificates, referral letters and radiology requests as branded PDFs.
- CRUD under `/api/v1/documents/` with patient/type/status filters,
  pagination, and soft-delete (archive).
- PDF generation endpoint (`POST /documents/generate`) with branded
  clinic letterhead (name, logo, address, registration number).
- `document.generated` event published on the event bus; consumed by
  `activity_journal` for timeline entries.
- Agent tool `generate_document` (WRITE, cloud-eligible — structured
  data only).
- `auto_install=False`, `removable=True`, own Alembic branch
  (`documents`), uninstall round-trip test.
- Default roles: admin full, dentist read+write, assistant read-only.
- Docs: technical overview/events/permissions pages, user manual en+es,
  module CHANGELOG, CLAUDE.md tools section.
- Frontend layer: document list page, creation/generation modal,
  sidebar navigation entry.
- i18n: en, es, de, hu locale keys for the module.
- Real PDF rendering in `pdf.py` (WeasyPrint off the event loop, four
  type-specific templates, escaped content). `generate_pdf` renders and
  persists the file under `storage/documents/{clinic_id}/` before
  flipping status and publishing the event.
- `GET /documents/{id}/download` streams the generated file as an
  `application/pdf` attachment (never-generated → 409, missing file →
  404).
- Letterhead settings endpoints (`GET/PUT /documents/settings/letterhead`)
  gated by core `admin.clinic.*`, persisted namespaced under
  `clinic.settings["documents"]["letterhead"]` with per-key fallback to
  the clinic profile; letterhead editor card on the settings page.
- Typed content schemas wired into `DocumentCreate` (validated against
  the document-type schema, dates normalized to JSON-safe ISO strings).
- `create_document` verifies the patient belongs to the caller's clinic
  (400 otherwise); tool args constrain `document_type` to a `Literal`
  and attribute `created_by` via `ctx.supervisor_id`.
- Router path params typed as `uuid.UUID` (malformed IDs → 422);
  removed `medication_catalog` from `depends` (never consumed).
- `doc_0001` declares `depends_on = ("pat_0003",)` so fresh installs
  order the patients chain before the `patients.id` FK.
- PDF storage honors `settings.TESTING` with a process-wide temp root
  (mirrors the media module), fixing CI runs that execute outside the
  compose `/app/storage` mount.
