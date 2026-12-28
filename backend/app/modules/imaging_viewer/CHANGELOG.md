# Changelog — imaging_viewer

## Unreleased

- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#1528): subscribes to `patient.restored` and re-activates only the studies and annotations the `patient.archived` cascade archived (new `archived_with_patient` column on both tables, `iv_0002`, with a backfill); the study list stayed empty after a restore and re-indexing orphaned the annotations. A study archived by hand, or whose file was deleted, stays archived, also when that happens while the patient is archived.
- fix(#1432): subscribes to `document.deleted` and archives the studies indexed on the deleted document, with their annotations; the study stayed listed while its render answered 404 "Study not found".
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1187): `index_imaging_study` caps `study_uid`/`modality` at 128/16 like `StudyIndexRequest`, so an over-long value is rejected by the tool instead of failing at flush.
- feat: ROI statistics. New read-only endpoint
  `GET /studies/{id}/roi-stats?x0&y0&x1&y1` (normalized 0-1 rectangle,
  `imaging_viewer.studies.read`) reporting mean, population standard
  deviation (ddof=0), min, max and pixel count of the study's native pixel
  values: modality LUT
  applied on the integer array, then `RescaleSlope`/`RescaleIntercept`,
  never the window or the VOI LUT, so the numbers do not move when the
  operator changes the display window. The decode front-half (dimension
  guards, geometry refusals, oversized-grid guard) is now shared with the
  render (`_read_pixel_dataset`), so both paths answer the same 422s with
  the same reasons and remedies (the value stage included). The panel
  gains a read-only "ROI stats"
  tool (drag a rectangle, transient readout, nothing persisted) that is
  available without the write permission, with locale strings in all 12
  locales (en and es authored, de/fr/it/pt translated, the remaining six
  carrying the English fallback).

- fix(#850): approve and reject lock the queue row (`FOR UPDATE`, `populate_existing`). Two decisions at once both passed the `pending` check: two approvals could file one X-ray under two patients (or the loser hit a 500 on the link's unique key), and an approval that started during a reject approved the rejected file. The second decision now waits and gets 409.

- feat: batch approve for the RVG queue. New `POST /rvg/imports/approve-batch`
  (same `imaging_viewer.rvg.write` permission) decides several pending
  imports in one call, each for its own explicit target patient, and
  reports per-item outcomes: an item that is already decided, names an
  unknown import/patient or has no source file fails by name while
  approved siblings stand (each item is its own transaction; failed items
  write nothing and stay retryable). The queue page grows pending-row
  checkboxes with select-all and two batch actions mirroring the row
  buttons (approve selected via suggestions / for the current patient),
  plus an approved-X-of-Y summary toast. 12-locale strings added.
- fix(#580 follow-up): `scan_watch_dir` counts a file that errors before a
  row can exist toward `failed` (it did `continue` without counting), so a
  scan where a file errored can no longer report zero failures. The
  errored file stays in the watch root for the next tick to retry.
- fix(#569 follow-up): the patient picker's search now debounces 250 ms
  instead of firing an API call on every keystroke; a trailing timer is
  cleared on unmount.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix(#679): `list_rvg_imports.status` is typed with a new
  `RvgImportStatus` Literal, so an unrecognized queue status is rejected by
  name instead of reporting an empty approval queue — which reads as
  "nothing is waiting".
- fix(#677): the tool parameters `patient_id`, `document_id` and `study_id`
  are typed `UUID` instead of `str`.
  The tool schema now advertises `format: uuid`, and a malformed id is
  rejected by `tool_registry.call`'s validation step naming the parameter,
  rather than reaching the handler and raising `badly formed hexadecimal
  UUID string`, which named nothing.

- feat(i18n): Hindi (`hi`) locale for the module's frontend layer.

- fix: the queue list stays visible when the counts call fails (counts
  fall back to empty instead of blanking the whole queue).
- fix: drop the stale `{total}` interpolation from the RVG queue title in
  ar/hu/pl/pt/ta (the title renders without params since the counts moved to
  the status tabs; en/de/es/fr/it already dropped it on main).
- fix(i18n): Telugu strings for the RVG linked-identities panel and status tabs.
- feat: manual scans surface a summary toast (scanned / new / auto-approved /
  failed counts).
- feat: RVG queue has per-status tabs with live counts (`GET
  /rvg/imports/counts`), so failed and rejected rows are visible without
  leaving the inbox. Row actions and suggestions show only on the pending
  tab; failed rows show their error; the title and empty state are
  tab-neutral.
- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- feat: RVG card lists linked sensor identities with patient names and an
  unlink action, so a wrong DICOM PatientID pairing can be corrected in
  place; approving also refreshes the links.
- fix: a failed approve reloads the queue and surfaces the backend's reason
  instead of the generic failure line, so a vanished file reads as what it
  is and re-dropping it retries cleanly (rows stay pending; Reject still
  removes stuck rows).
- fix: patient selector shows a loading state while resolving `?patient_id=`
  and falls back to an "Unknown patient" label instead of the raw UUID.
- fix: study cards render the date in the clinic locale instead of raw ISO;
  annotation delete buttons carry an aria-label.
- fix: the ruler never produced millimetres on a real study.
  `extract_dicom_tags` stores `PixelSpacing` as `str(MultiValue)`
  (`"[0.1, 0.1]"`) and the spacing parser only understood the raw DS form
  (`"0.1\\0.1"`), so every ruler read "no pixel spacing". The parser now
  accepts both; already-indexed studies are fixed without re-indexing.
- fix: RVG approve could attach another capture's image. Sensors reuse file
  names (`IMG0001.dcm`), and pending files were parked and looked up by name,
  so approving the second capture read the first one's bytes. Pending files
  now live under `pending/<content_hash>`, approve only accepts bytes whose
  SHA-256 matches the row, and reject retires its file to `processed/` too.
- fix: the render now applies the DICOM value pipeline before windowing:
  Modality LUT, then `RescaleSlope`/`RescaleIntercept`, then a VOI LUT
  (PS3.3 C.11.1 order). `RescaleSlope`/`RescaleIntercept` were ignored
  entirely before, so a study carrying them was windowed in the wrong
  units, and a Modality LUT Sequence was skipped. The modality LUT runs on
  the integer array, before the float conversion, because it indexes with
  the stored values.
- fix: multi-frame, colour and compressed studies answer 422 with the
  reason and the remedy ("multi-frame study (12 frames) is not renderable
  yet", "colour study is not renderable", "compressed transfer syntax
  ... needs a decoder plugin that is not installed on the server") instead
  of the generic "pixels do not render" that Pillow's 3D-array failure
  produced. No new codec dependency is added to the backend image for this.
- fix: the study card shows the study date (with a "No study date"
  fallback, 10 locales) instead of the raw `study_uid`; the uid stays
  available as a tooltip, since it is a machine identifier.
- fix: the annotation canvas sets `touch-action: none`, so drawing a
  measurement with a finger no longer scrolls the page instead.
- perf: the render resolves the document's storage path first and ends its
  transaction before the storage read and the CPU-bound decode, so a slow
  fetch no longer holds a pooled connection and a snapshot. The study and
  document are still re-checked against the clinic.
- fix: the viewer fetched the render through a relative `<img src>`, which
  404s whenever the API is on another origin (docker-compose, Coolify). The
  PNG now arrives as an object URL via `api.raw()`, the credentialed
  same-origin pattern from the media layer's `getDocumentBlobUrl`; the URL is
  revoked on study change and unmount. `StudyViewer` is gone (it rendered the
  same PNG a second time as `AnnotationPanel` already did); its compliance
  "visualization only, never a diagnosis" note now lives under the canvas.
- fix: ruler mm was the normalized point distance times a single pixel-spacing
  value, so it ignored the image's aspect ratio and reported a plausible but
  wrong number (0.35 mm for a 100x200 image measured corner-to-corner at
  0.5 mm). It now scales each axis by its own pixel count and applies
  `PixelSpacing`'s `[row\column]` order: 111.8 mm for that image. Still absent,
  never guessed, when Rows/Columns or spacing are missing.
- fix: a scanned RVG file was moved to `processed/` by the scan, while
  approve only looked in the clinic root, so every queued approval answered
  404 "Source file no longer in the watch folder" and the queue's approve
  button was dead. Files awaiting a human decision now park in `pending/`;
  approve reads from there (with `processed/` and the root probed for rows
  created by earlier scans) and retires the file to `processed/` once decided.
  Covered by a new scan -> approve HTTP test.
- fix: `GET /studies/{id}/render` decoded PNGs synchronously inside the async
  handler, blocking the event loop; rendering now runs via `asyncio.to_thread`
  (the `budget`/`billing` PDF pattern).
- fix: a crafted DICOM header could claim an enormous pixel grid and take the
  worker out with an OOM kill (no traceback, no response). The render refuses
  grids over 80 MP (generous for a stitched pano, ~640 MB of float64 avoided)
  with a clean 422, checked from Rows x Columns before any array exists.
- fix: the photo picker hid `.dcm` behind `accept="image/*"`, so DICOM could
  not be chosen even though the upload path accepts it; both inputs now list
  `.dcm`/`application/dicom`.
- Review round 2: backend PNG render (`GET /studies/{id}/render`,
  server-side windowing, 422 when undecodable) replaces the OHIF
  iframe + DICOMweb façade + frame proxy (all removed with their
  tests); annotation canvas draws over the PNG. Indexing is
  idempotent (unique clinic+document, 201 new / 200 existing);
  the upload handler is flush-only inside a savepoint with a single
  byte fetch (ADR 0019) and sniffs `DICM` for octet-stream uploads;
  RVG watch files handled by a tick go to `processed/`; `/imaging` has a
  patient picker; `rvg/scan` requires `rvg.write`; `study_date`
  parses from tags; timeline subscribes to `imaging.study_indexed`.
- fix: current `useApi` contract (`api.del`, `{ query }`) + `noUncheckedIndexedAccess`
  (`[noteAt]`, first-study guard) in the layer; `noPatientHint` drops the
  `<uuid>` placeholder (vue-i18n build rejects HTML-like messages).
- fix: standalone `patient_id`/`document_id`/`study_id` indexes mirrored in
  `iv_0001`–`iv_0003` (model↔migration parity, L33); full 10-locale layer
  (fr/de/pl/it/ta/hu/ar/pt); `numpy` deferred to the `imaging_ai` PR.

- Human annotation overlays (T2): ruler (server-computed mm from pixel
  spacing, absent-never-guessed), freehand, notes on studies; normalized
  0-1 coordinates, originals immutable, archive-cascades. Display rules per
  `docs/technical/pano-overlay-design.md`. New `imaging_annotations`
  table (`iv_0003`), `list_study_annotations` agent tool.

- RVG watch-folder import (T1): content-hash dedup scan, DICOM-identity
  patient matching (national_id/DOB/name scoring, ambiguity-safe), approval
  queue UI on `/imaging`, approved identity links for auto-import, 90s
  scheduler tick + manual scan endpoint. New `rvg.read`/`rvg.write`
  permissions, `RvgLink`/`RvgImport` tables (`iv_0002`), `list_rvg_imports`
  agent tool. Design: `docs/technical/rvg-import-design.md`.
- Initial module: DICOM study index on media documents + clinic-scoped frame
  proxy + embedded OHIF viewer page (`v3.12.14`, MIT — see `NOTICE.md`).
- `imaging.study_indexed` event (emitted) + `media.photo_uploaded` auto-index
  and `patient.archived` cascade (consumed).
- DICOMweb-minimal façade (`GET /dicomweb/studies`, WADO frame path) for the
  vendored OHIF build (`frontend/public/ohif/`: config + build script; dist
  itself stays untracked).
