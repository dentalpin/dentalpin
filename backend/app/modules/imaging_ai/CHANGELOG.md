# Changelog — imaging_ai

## Unreleased

- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#570 follow-up): the patient picker on the AI queue page now
  debounces its search 250 ms instead of firing an API call on every
  keystroke; a trailing timer is cleared on unmount.

- fix(#768): every `SELECT … FOR UPDATE` in this module now re-reads the locked row (`populate_existing`). A locking select on a row already in the session returned the cached instance with its pre-lock values. A guard test now enforces this across the tree.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix(#677): the tool parameters `patient_id`, `document_id`,
  `series_document_ids` and `job_id` are typed `UUID` instead of `str`.
  The tool schema now advertises `format: uuid`, and a malformed id is
  rejected by `tool_registry.call`'s validation step naming the parameter,
  rather than reaching the handler and raising `badly formed hexadecimal
  UUID string`, which named nothing.

- feat(i18n): Hindi (`hi`) locale for the module's frontend layer.

- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- fix: patient block is a single searchable select initialized from
  `?patient_id=`; job list polls on the scheduler-tick cadence; failed and
  cancelled jobs carry review state `not_applicable` instead of `pending_review`.
- fix: pano can now complete a real run against `dental-pano-ai`. Upstream
  writes only `<output>/<stem>.csv` unless `--debug` is passed, and puts the
  overlays in `<output>/<stem>/`; the runner passed no `--debug` and scanned
  only the top level, so every real run reported "pano produced no images"
  and the findings CSV was dropped. It now passes `--debug`, reads artifacts
  recursively, and ingests the CSV as a draft (`text/plain`, `ai-findings`
  tag) alongside the overlays.
- fix: the pano checkout's model paths are resolved as `./models/...`
  relative to cwd, and the subprocess inherited the backend's cwd, so the
  load failed before inference; it now runs with the checkout as cwd.
- fix: the pano interpreter is operator-configurable via
  `DENTALPIN_PANO_PYTHON`, so a checkout can run on its own venv. Its
  `main.py` imports torch, detectron2 and ultralytics (AGPL) and pins
  `pillow==9.5.0`; the promise that those stay out of the backend image now
  holds instead of being documentation.
- fix: nnU-Net receives the weights dir as `nnUNet_results` (it resolves
  `-d 112` through that variable, so the existence-checked dir was
  previously dropped and the subprocess searched the backend's cwd), and
  asks for exactly the folds present under the weights dir. The public
  Zenodo zip ships `fold_0` only, while `nnUNetv2_predict` defaults to
  `-f 0 1 2 3 4` and aborted on `fold_1`.
- fix: the test double for pano now mimics upstream's real output layout
  and its cwd-relative model loading, so the round-1 failure mode (our tests
  green, every real run broken) is caught here.
- fix: a supervised agent session queues directly instead of proposing,
  since its tool call was already human-confirmed; an autonomous session
  still proposes.
- fix: the two meanings of the confirm button are now distinct labels
  ("Authorize run" vs "Mark reviewed"), making the §4 review step explicit
  (all 10 locales).
- fix: `list_dicom_documents` filters DICOM by mime/extension in SQL
  instead of loading every document of the patient and discarding rows in
  the router; `POST /ai-jobs/{id}/confirm` validates its response model like
  the other routes; `AiJob.document_id` is a real FK to `documents.id`
  (media was already a declared dependency, so no new `depends_on`).
- fix: draft lifecycle documented — confirmed drafts keep their `ai-draft`
  tag and title, and unconfirmed drafts stay in the patient's documents list
  until reviewed (intended for v1).
- feat: propose/confirm lifecycle (review #504): agent proposals execute
  only after a clinician confirm stamps `queued_by`; scheduler tick
  (`imaging_ai_queue` every 60 s, row-locked claim) executes queued jobs
  from every path; stuck `running` jobs fail after 2 h. HTTP route no
  longer dispatches its own BackgroundTask.
- feat: default backend is now `pano` (the path that runs end to end on
  single-frame input); `nnunet` reads `DENTALPIN_NNUNET_WEIGHTS` +
  `DENTALPIN_NNUNET_ALLOW_CPU`, refuses without weights/CUDA, takes a
  DICOM series (≥2 slices) stacked to `<case>_0000.nii.gz` via the new
  `volume.py`, and both CLI contracts are pinned by argv tests.
- feat: artifacts are drafts (compliance §4): kind `document` (never
  gallery `xray`), no media pairing written, source linkage on the job
  row only; `POST /ai-jobs/{id}/confirm` records the clinician review
  (`imaging.ai_job_confirmed`); page shows draft overlays + Confirm.
- feat: runnable UI — patient picker (search or `?patient_id` deep link),
  DICOM series picker (`GET /patients/{id}/dicom-documents`), backend
  select, queue/confirm/cancel from the page; screen docs en+es.
- fix: `study_id` dropped (opaque, unvalidated); OCR backend extracted
  (follow-up module, next to expenses); pano weights ship BYO with a
  license warning (S3 tarball has no stated terms — confirm before
  production use).
- fix: `noPatientHint` drops the `<uuid>` placeholder (vue-i18n build
  rejects HTML-like messages).
