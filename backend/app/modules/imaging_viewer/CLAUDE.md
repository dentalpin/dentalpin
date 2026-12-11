# imaging_viewer module

In-app DICOM study viewer. Indexes media documents holding DICOM bytes as
viewable studies and renders them to PNG (server-side windowing) for the
viewer and the annotation canvas. Pixel data stays in the referenced media
`Document`; this module owns the study index row + the clinic-scoped
renderer.

## Public API

Routes mounted at `/api/v1/imaging_viewer/`.

- `GET    /patients/{id}/studies`        — list a patient's studies; `imaging_viewer.studies.read`
- `GET    /studies/{id}`                 — single study metadata; `imaging_viewer.studies.read`
- `POST   /patients/{id}/studies/index`  — index a media document as a study (201 new, 200 already indexed); `imaging_viewer.studies.write`
- `GET    /studies/{id}/render`          — PNG render (422 when undecodable); `imaging_viewer.studies.read`
- `GET    /studies/{id}/roi-stats`       — native-value stats for a normalized rect (422 when undecodable); `imaging_viewer.studies.read`
- `DELETE /studies/{id}`                 — soft-archive (204); `imaging_viewer.studies.write`
- `POST   /rvg/scan`                     — scan the clinic watch folder now; `imaging_viewer.rvg.write`
- `GET    /rvg/imports` (+`/{id}`)       — approval queue (filter `?status=`); `imaging_viewer.rvg.read`
- `POST   /rvg/imports/{id}/approve`     — materialize document + study, store link; `imaging_viewer.rvg.write`
- `POST   /rvg/imports/approve-batch`    — approve several pending imports, per-item outcomes; `imaging_viewer.rvg.write`
- `POST   /rvg/imports/{id}/reject`      — keep row for audit; `imaging_viewer.rvg.write`
- `GET    /rvg/links`                    — approved DICOM-identity links; `imaging_viewer.rvg.read`
- `DELETE /rvg/links/{id}`               — drop a link (204); `imaging_viewer.rvg.write`
- `GET    /studies/{id}/annotations`     — overlay list; `imaging_viewer.studies.read`
- `POST   /studies/{id}/annotations`     — ruler/freehand/note (201, 422 on bad payload); `imaging_viewer.studies.write`
- `DELETE /annotations/{id}`             — archive overlay (204); `imaging_viewer.studies.write`

Cross-clinic ids resolve to 404 (`LookupError` in the service) — never an oracle.
Decided RVG rows answer 409 (`RvgConflictError`) on re-decide — never a 500.

## Data model

`ImagingStudy`: UUID PK, `clinic_id` (indexed FK), `patient_id` (indexed FK),
`document_id` (FK to `documents.id`), `study_uid`, `modality`, `study_date`,
`dicom_metadata` JSONB (extracted tags), `status` (`active`/`archived`),
`archived_with_patient` (bool, see Events). `ImagingAnnotation` carries the
same marker. Soft-delete only — patient data is never hard-deleted.

DICOM tag extraction (`service.extract_dicom_tags`) degrades gracefully: without
pydicom installed (or on malformed bytes) indexing still succeeds with the
caller-supplied `study_uid`/`modality` and empty tags.

RVG queue tables: `RvgLink` (unique clinic + DICOM PatientID →
patient, `created_by` attributes auto-imports) and `RvgImport` (unique clinic
+ content hash → file queue state: pending/approved/rejected/failed).
Matching scores national_id +60, DOB +25, name-token overlap up to +30;
threshold 40, ties stay suggestion-less. A 90s scheduler tick
(`get_scheduled_jobs` → `rvg_watch_tick`) scans
`<DENTALPIN_RVG_WATCH_DIR>/<clinic_id>/`; unset root is a silent no-op.
Handled files are filed by outcome: rows still awaiting a decision go to
`pending/<content_hash>` (approve reads and hash-checks the bytes from
there; approve/reject retire the file to `processed/`), rows the tick
decided itself go to `processed/`.
Design: `docs/technical/rvg-import-design.md`.

Annotation overlays (T2): `ImagingAnnotation` rows hold normalized
0-1 coordinates + optional server-computed mm (ruler + pixel spacing only —
never guessed). Originals immutable; study archive cascades; no new
permissions (read→`studies.read`, draw→`studies.write`). Display rules follow
`docs/technical/pano-overlay-design.md`. ROI statistics live on
`GET /studies/{id}/roi-stats`: native pixel values (modality LUT +
rescale, no windowing) over a normalized rectangle, same decode contract
and refusals as the render - compressed transfer syntaxes still answer
422 with the codec remedy.

## Dependencies

`manifest.depends = ["media", "patients"]`. Imports of `Document`,
`get_storage_backend`, and the `PHOTO_UPLOADED` event from `media` are legal
through the declared dependency. No other cross-module coupling.

## Permissions

- `imaging_viewer.studies.read` — list / view / PNG render.
- `imaging_viewer.studies.write` — index / archive.
- `imaging_viewer.rvg.read` — approval queue / links.
- `imaging_viewer.rvg.write` — scan trigger / approve / reject / unlink (dentist + admin).

## Tools exposed

| Tool | Category | Wraps | Permission |
|---|---|---|---|
| `list_imaging_studies` | READ | `ImagingStudyService.list_studies` | `imaging_viewer.studies.read` |
| `get_imaging_study` | READ | `ImagingStudyService.get_study` | `imaging_viewer.studies.read` |
| `index_imaging_study` | WRITE | `ImagingStudyService.index_study` | `imaging_viewer.studies.write` |
| `list_rvg_imports` | READ | `RvgService.list_imports` | `imaging_viewer.rvg.read` |
| `list_study_annotations` | READ | `AnnotationService.list` | `imaging_viewer.studies.read` |

## Events emitted / consumed

- Emits `imaging.study_indexed` on every index (study_id, clinic_id, patient_id,
  document_id, study_uid).
- Consumes `media.photo_uploaded` → auto-indexes DICOM and sniffed-DICOM
  uploads inside a savepoint (best-effort, never raises into the
  publisher, never poisons the upload session).
- Consumes `patient.archived` → cascade soft-archive of the patient's studies
  and their annotations (marked `archived_with_patient = true`), reject of
  their pending RVG suggestions, drop of their identity links.
- Consumes `patient.restored` → re-activates only the studies and
  annotations carrying `archived_with_patient` and clears the marker (#1528).
  An annotation archived by hand never carries the marker. A study archive
  (`DELETE /studies/{id}`) or a `document.deleted` clears it on the study
  and its annotations, so those rows stay archived even
  when it happens while the patient is archived. A study whose document was
  indexed again meanwhile stays archived (one active study per document).
  Rejected RVG suggestions and dropped identity links are not restored.
- Consumes `document.deleted` → soft-archive of the studies indexed on that
  document and their annotations, in the publisher's session (ADR 0019).

## Lifecycle

- `installable=True`, `auto_install=False`, `removable=True`.
- Migrations on the `imaging_viewer` Alembic branch: `iv_0001` (squashed per
  review), depending on `media@med_0002` (the `documents` table must exist
  first); `iv_0002` adds `archived_with_patient` and backfills it (depends on
  `pat_0001` and `med_0003`, whose flags it reads).

## Gotchas

- **Render re-checks both rows** (study + document) against `clinic_id` —
  a study id alone is never trusted.
- **The render PNG must be fetched through `api.raw()` + an object URL**, not
  a relative `<img src>`: the API is on another origin in docker-compose and
  Coolify, so a relative path 404s (and cannot carry the session). The media
  layer's `getDocumentBlobUrl` is the pattern; revoke the URL on change/unmount.
- **Rendered pixels are bounded** (`MAX_RENDER_PIXELS`, 80 MP, checked from
  Rows x Columns *before* decoding) and rendering is off the event loop
  (`asyncio.to_thread`). A crafted header without the bound is an OOM kill,
  not a 422.
- **The render applies the DICOM value pipeline in order**: Modality LUT on
  the integer array → float → `RescaleSlope`/`RescaleIntercept` → VOI LUT →
  window. The modality LUT indexes with stored values, so it must run
  before the float conversion; reordering it silently corrupts the greys.
- **Unsupported geometry is refused by name** (multi-frame, colour,
  encapsulated transfer syntax) with the remedy in the 422 body. Adding a
  codec dependency to the backend image for compressed syntaxes is an
  explicit product decision, not a fix.
- **Ruler mm needs image dimensions**: normalized points are image fractions,
  so `dx = (x2-x1)*Columns`, `dy = (y2-y1)*Rows`, and `PixelSpacing` is
  `[row\column]`. Scaling the normalized distance by one spacing value is
  wrong whenever the image is not square.
- **No PHI in render URLs** beyond the opaque study id.
- **Viewer output is visualization, never diagnosis** (Slicer-license §4 posture).
- `pydicom` + `numpy` are backend dependencies of this module (`pyproject.toml`);
  without them tags stay empty and renders answer 422.

## CHANGELOG

See `./CHANGELOG.md`.
