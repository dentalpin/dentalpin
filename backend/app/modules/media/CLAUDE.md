# Media module

Patient documents, images, file storage abstraction. Owns the
generalized polymorphic attachment plumbing (issue #55) — any module
that needs to attach a Document to one of its rows talks to this
module via `AttachmentService` + the `attachment_registry`.

## Public API

Routes mounted at `/api/v1/media/`.

### Documents (administrative — PDFs, consents, …)

- `POST   /patients/{id}/documents`        — multipart upload; `media.documents.write`
- `GET    /patients/{id}/documents`        — list, filter `document_type`, `media_kind`
- `GET    /documents/{id}`                 — metadata
- `GET    /documents/{id}/download?variant=full|medium|thumb`
  Requests without a variant are recorded as views. Use `variant=full`
  for an explicit download that creates a separate access event.
- `PUT    /documents/{id}`                 — patch metadata
- `DELETE /documents/{id}`                 — soft-archive

### Photos / X-rays (taxonomy-aware)

- `POST   /patients/{id}/photos`           — multipart with `media_kind`, `media_category`,
  `media_subtype`, `captured_at?`, `paired_document_id?`. Generates
  `thumb` + `medium` derivatives via Pillow and reads EXIF for
  `captured_at` when omitted.
- `GET    /patients/{id}/photos`           — gallery list with filters
  (`media_kind`, `media_category`, `media_subtype`, `captured_from`,
  `captured_to`, `pair_status`).
- `PATCH  /documents/{id}/photo-metadata`  — edit category / subtype /
  capture date / tags / pairing.
- `POST   /documents/{id}/pair/{other_id}` — set bidirectional
  before/after pairing (same patient enforced).
- `DELETE /documents/{id}/pair`            — remove pairing.
  Both need `media.documents.write`; `PhotoLightbox` shows Pair / Unpair
  only with that permission, Compare to every reader (#1901).

### Polymorphic attachments

- `POST   /attachments`                    — `{document_id, owner_type,
  owner_id, display_order?}`. Owner resolved via the registry.
- `DELETE /attachments/{id}`               — unlink (Document stays).
- `GET    /attachments?owner_type&owner_id` — list for an owner.

## Dependencies

`manifest.depends = ["patients"]`. No outbound coupling to consumer
modules — they register their owner_types into us at import time
through `attachment_registry`.

## Permissions

- `media.documents.read` / `media.documents.write` — file CRUD.
- `media.attachments.read` / `media.attachments.write` — link CRUD.

## Events emitted

- `document.uploaded` — every upload, photos and X-rays included. The
  de-duplication is the *subscriber's*: `patient_timeline` drops
  `media_kind` `photo`/`xray` here because `media.photo_uploaded` gives
  them their own card.
- `document.deleted`
- `document.archived` is declared in `EventType` but **not published**: the
  `patient.archived` cascade soft-archives documents without an event.
- `media.photo_uploaded` — photo-aware variant fired alongside
  `document.uploaded` whenever `media_kind ∈ {photo, xray}`.
- `media.attachment_linked` / `media.attachment_unlinked`
- `media.pair_created` / `media.pair_removed`

## Events consumed

- `patient.archived` → cascade soft-archive of the patient's active
  documents; each gets `extra_data.archived_with_patient = true`.
- `patient.restored` → reverse the cascade: only documents carrying that
  flag go back to active (and lose it). A document staff deleted
  (`DELETE /documents/{id}`, before or during the archive) has no flag and
  stays deleted (#1471). `med_0003` backfilled the flag for rows archived
  before it existed: an archived patient's archived documents got it (so
  a document deleted before that patient's archive still returns once);
  an active patient's archived documents did not.

## Lifecycle

- `removable=False`. Treatment_plan, clinical_notes, patient_timeline
  depend on this module.

## Gotchas

- **Deleted documents are `status = "archived"`, not gone** (#1431).
  Paths that act on a document (`PUT`, `PATCH photo-metadata`, attach,
  pair, pair target on upload) load it with
  `DocumentService.get_active_document` and answer 404 for archived
  rows; `AttachmentService.list_by_owner` hides links to archived
  documents (the link row stays, so `patient.restored` brings them
  back). `get_document` still returns archived rows on purpose: download,
  `GET /documents/{id}`, `DELETE`, unpair and the pair-link clean-up use it.
- **Filenames go out through `core.http_headers.content_disposition`**
  (#1015): headers are latin-1, so a raw `ő` or `–` in the name was a 500.
- **GDPR erasure retains files and imaging.**
  `erasure.MediaErasureContributor` owns the `media` coverage scope
  (ADR 0038, #657) and writes nothing: radiographs, clinical photos and
  scanned consents are care records (Art. 17(3)(c)/(h)). `title`,
  `description`, `original_filename` and the stored file itself are all
  free-form, so all three erasure categories are declared.

- **Storage backend is pluggable** (`STORAGE_BACKEND` env var).
  `local` (Docker volume via `aiofiles`) or `s3` (`storage/s3.py`,
  boto3 client run through `asyncio.to_thread`; bucket required,
  region/endpoint optional, empty credentials use the AWS chain). Both
  implement the same four seam methods (`store`, `retrieve`, `delete`,
  `exists`), so upload/download/archive flow unchanged. ADR 0012 PR-3
  (S3CompatibleStorage in core) can keep this precedent instead of
  aioboto3: boto3's sync client wrapped in `asyncio.to_thread` is the
  accepted non-blocking mechanism here.
  Switching an install that already has files: S3 keys use the same
  relative paths as the local backend, so copy the volume into the
  bucket **before** flipping the backend
  (`aws s3 sync "$STORAGE_LOCAL_PATH" "s3://$STORAGE_S3_BUCKET/" --exclude "backups/*"`
  or `mc mirror`) - otherwise existing documents 404. `documents/`
  (generated PDFs) and `migration-import/` always stay on the local
  volume, so the volume is still required in S3 mode; for the same
  reason `dentalpin db backup` still tars it and reminds that the
  bucket needs provider-side backup (versioning or replication).
- **Thumbnails** are precomputed on upload (`thumbnails.py`) at two
  sizes (`{path}.thumb.jpg`, `{path}.medium.jpg`). Originals stay
  untouched. The download endpoint accepts a `variant` query param.
- **EXIF capture timestamp** is extracted server-side via Pillow in
  `exif.py`. Manual override via `PATCH /documents/{id}/photo-metadata`.
- **MIME validation is mandatory** — see `validation.py`. The photo
  path extends the base allowlist with `image/heic|heif|webp|gif` so
  iOS uploads work without per-clinic config changes.
- **Files must be scoped by `clinic_id`** in the storage layout.
- **`media_attachments.owner_type` has no CHECK constraint** by design
  — see ADR 0007. Validation lives in `attachment_registry`.

## Related ADRs

- `docs/adr/0001-modular-plugin-architecture.md`
- `docs/adr/0003-event-bus-over-direct-imports.md`
- `docs/adr/0007-polymorphic-attachment-registry.md`
- `docs/adr/0008-photo-storage-retention-stub.md`

## CHANGELOG

See `./CHANGELOG.md`.
