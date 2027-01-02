# Changelog — media module

## Unreleased

- fix: `thumbnails._render` skips images over `MAX_PIXELS` (80 million), the limit the imaging viewer uses; the gallery falls back to the original. JPEGs are decoded at a reduced size first, so large phone photos keep their thumbnails.
- fix(#1901): `PhotoLightbox` shows the before/after Pair and Unpair buttons only with `media.documents.write`, the permission the pair routes require; roles that can only view photos got the buttons and a 403. Compare on an existing pair stays for readers.
- fix(#1762): `PhotoCard`, `PhotoLightbox` badges and the pair picker show the `photoGallery.kind/cat/sub.*` labels (new `frontend/utils/mediaLabels.ts`) instead of the raw `media_kind` / `media_category` / `media_subtype` codes; new `photoGallery.kind.*` keys in all locales.
- fix(#1480): the patient Documents tab (`DocumentGallery`) goes back to page 1 when the type filter changes; it kept the current page, so filtering from page 3 showed an empty "No documents yet" list with no pager to get back.
- fix(#1457): the patient photo gallery has a "Load more" button that appends the next 60 photos, so photos past the newest 60 can be opened and paired; a category change goes back to page 1 and a pairing re-reads every loaded page (`usePhotos.fetchPhotos(..., { append })`, new `reloadPhotos`). "Showing N of M" now fills in its numbers.
- fix(#1471): `patient.restored` re-activates only the documents the `patient.archived` cascade archived (flagged `extra_data.archived_with_patient`); a document staff deleted no longer comes back after an archive + restore cycle. `med_0003` backfills the flag (data only).
- `document.deleted` is published with `db=db`, so its subscribers commit or roll back with the delete (#1432).
- fix(#1431): a deleted (archived) document drops out of `GET /attachments` (`list_by_owner`) and answers 404 to attach, pair (either side, `photo-metadata` and paired upload included), `PUT` and `PATCH photo-metadata`, via the new `DocumentService.get_active_document`; pairing a photo with itself through `PATCH photo-metadata` is a 400 instead of a 500. Download and `GET /documents/{id}` still serve archived rows.
- fix(#1392): re-pairing a photo (`pair`, `photo-metadata`, or paired upload) or deleting a paired document (`delete_document`) now clears `paired_document_id` on any displaced or surviving partner instead of leaving stale or dangling pair links.
- fix(#1015): downloads of files named outside latin-1 (`ő`, `–`, Hindi, decomposed accents) work; the name goes out as `filename*` with an ASCII fallback.

- Audit document and photo views in ten-minute windows and each explicit download separately. (#903).

- fix(#834): the S3 backend's `retrieve` read the object body (`StreamingBody.read()`, the actual download) on the event loop; only `get_object` ran in the worker thread. A large file stalled every other request for the length of the download. Both now run in the thread.

- feat: S3-compatible object storage backend (`storage/s3.py`) behind the
  existing `StorageBackend` seam, selected with `STORAGE_BACKEND=s3` (T6).
  `STORAGE_S3_BUCKET` is required in that mode; `STORAGE_S3_REGION` /
  `STORAGE_S3_ENDPOINT_URL` target MinIO/Wasabi/R2 and empty credentials
  fall back to the standard AWS chain. The factory refuses `s3` without a
  bucket instead of failing on the first upload (the unknown-backend-name
  ValueError is pre-existing and now test-covered); prod/coolify composes
  interpolate `STORAGE_BACKEND` with a `local` default so the template's
  opt-in flips the real switch. SDK calls run via `asyncio.to_thread` so
  the sync boto3 client never blocks the event loop. Keys are forwarded
  in all three deployment compose files and documented in the shipped
  `.env` templates; boto3 added to `pyproject.toml` (uv.lock updated).
  17 tests, 23 cases (the three NOT_FOUND codes are parametrized)
  cover the seam methods (store/retrieve/delete/exists), the full
  NOT_FOUND code set -> FileNotFoundError mapping, unexpected-error
  passthrough, response-body closing, constructor wiring and the
  factory guards.

- docs: S3 cutover notes for the maintainer's pre-merge review. In
  `STORAGE_BACKEND=s3` mode `dentalpin db backup` now prints a line
  naming the bucket and saying the media must be backed up on the
  provider side (versioning or replication) - the storage tarball only
  ever covered the local volume. The same note went into
  `docs/workflows/backup-restore.md` and the operations manual (en/es);
  `media/CLAUDE.md` documents the switch-over for an install that
  already has files (copy the volume into the bucket first, excluding
  `backups/`; `documents/` and `migration-import/` stay local so the
  volume is still required). Three new `db backup` tests cover the
  notice (printed, printed also with `--skip-storage`, silent in local
  mode).

- fix(#743): emptying a document's description in the edit modal kept the
  old text. The modal sent `|| undefined` (key dropped) and
  `update_document` skipped every `None`. The modal now sends `null` and
  the service stores it for `description` (`_CLEARABLE_DOCUMENT_FIELDS`);
  other `None` / omitted fields are still left untouched.
- fix(#730): the patient document/photo gallery pager never changed page. It bound `v-model` / `:page-count`; Nuxt UI v4 needs `v-model:page` / `:items-per-page`, so documents after the first 12 were unreachable.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- docs(#711): the events doc said the module publishes nothing; it
  publishes seven events, now tabled. CLAUDE.md also put the
  photo/X-ray de-duplication in the publisher — it lives in
  `patient_timeline`'s handler, `document.uploaded` fires for every upload
  — and listed `document.archived` as emitted while nothing publishes it.
- fix(#697): the upload controls' "Change" button and the "Optional"
  field hint, and the photo/document/attachment toasts, existed in no
  locale file — the hardcoded default message rendered for every
  language (`Cambiar`, `Opcional`, "Error loading photos"). The keys
  (`actions.change`, `common.optional`, `documents.viewError`,
  `attachments.linkError`, `photoGallery.{fetchError,uploadError,uploadSuccess}`)
  are now in all 12 host locales and the defaults are dropped.

- fix(#631): the document card's view tooltip used `common.view`, which
  exists in no locale file, so it rendered the key string; it now reuses
  `common.viewDetails`, matching the button's own `aria-label`. The
  before/after pairing toast uses the existing `photoGallery.pair.paired`
  instead of a hardcoded English default, so it is translated.
- feat(#657): owns the `media` GDPR erasure coverage scope
  (`get_erasure_contributors()`). Imaging, clinical photos and uploaded
  patient files are retained as care records (Art. 17(3)(c)/(h)). One of
  the three scopes that replaced `gdpr`'s hardcoded `clinical` row.

- fix: the download `Content-Disposition` filename is sanitized (quotes,
  backslashes and control characters stripped, `document` fallback) — the
  stored name comes from the uploader and must never reach the header
  verbatim.
- fix: gallery and photo-upload preview render a generic placeholder for
  non-image files (e.g. DICOM) instead of a broken `<img>`.
- fix: `application/octet-stream` uploads pass validation when the
  filename ends in `.dcm` (browsers sniff DICOM that way) — the
  viewer's `DICM` magic check, not the mime, decides radiology.
  Anything else stays rejected.
- fix(events): `create_document` publishes `document.uploaded` /
  `media.photo_uploaded` transactionally (`db=db`, ADR 0019) — any
  subscriber declaring a `db` handler (e.g. imaging_viewer's DICOM
  auto-index) previously crashed every photo/X-ray upload with
  RuntimeError; the index now shares the upload's session.
- fix(#452): the document list, delete and update go through `useApi` (401 → refresh → retry, CSRF, SSR cookies); the upload stays on `$fetch` for FormData/progress and retries once after `auth.refresh()` on 401, ending the session when the refresh fails.

- fix(#431 review round 3): `unarchive_patient_documents` docstring
  says every archived document is restored (matches the query).
- fix(#431 review): `patient.restored` handler reverses the document
  archive cascade (transactional).
- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).

- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- fix(#127): every icon-only button in the module's frontend has an i18n-sourced `aria-label` (screen readers announced them as just "button").

- fix(#184): type-check clean — drop the `onRequest` hook that cast ofetch's `Headers` to delete `Content-Type` (ofetch already leaves it unset for `FormData`).
- fix(#183): `patient.archived` cascade is transactional (ADR 0019) — the documents are archived with the patient, and no longer stay archived when the request rolls back. Covered end-to-end now that it shares the publisher's session.
- fix(events): repair the `patient.archived` cascade, which had never
  run (audit event-bus #1, #95). The handler signature took
  `(self, db, data)` but the bus calls `handler(data)`, raising
  `TypeError` on every archive; it also read `data["clinic_id"]` while
  the publisher sent only `patient_id`. Handler now takes `(data)`,
  opens its own session + commits (publish-before-commit), and guards a
  missing payload. Depends on the patients publisher now emitting
  `clinic_id`.

- perf(lists): drop the ``select_from(query.subquery())`` count
  anti-pattern in ``DocumentService.list_documents`` and
  ``PhotoService.list_photos``; both lists now count via a direct
  ``COUNT(Document.id)`` over the same filter set.
- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).
- **0.2.0 (issue #55)** — Photo gallery + generalized polymorphic
  attachments (2026-05-02):
  - `Document` gains `media_kind`, `media_category`, `media_subtype`,
    `captured_at`, `paired_document_id`, `tags` columns. New
    `media_attachments` table replaces both `clinical_note_attachments`
    and `treatment_media`.
  - New endpoints: photo upload (`POST /patients/{id}/photos`) with
    EXIF + Pillow thumbnail generation, gallery list, before/after
    pairing, `/attachments` polymorphic CRUD.
  - Owner-type registry in `attachment_registry.py` — clinical_notes
    and treatment_plan register their owner_types at import time
    (ADR 0007).
  - New permissions `media.attachments.read` / `media.attachments.write`.
  - New events `media.photo_uploaded`, `media.attachment_linked`,
    `media.attachment_unlinked`, `media.pair_created`,
    `media.pair_removed`.
  - Pillow added as a backend dependency.
  - HEIC / HEIF / WebP / GIF added to the photo MIME allowlist.

## 0.1.0 — initial

- Local storage backend with MIME and size validation.
- `document.uploaded`, `document.deleted` events.
- Subscribes to `patient.archived` for cascade.
